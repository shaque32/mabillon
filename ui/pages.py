"""Server-rendered pages of the expert review screen. Pure functions of the case database.

This module holds what every page shares (Page and its top bar, the banners, the folds, the
labels) and the Claims and claim pages. Each other page has a module of its own beside it
(ui/overview_page.py, ui/setup_page.py and so on), which imports from here, never the reverse.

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

import re
import sqlite3
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from urllib.parse import quote as urlquote

from core import pipeline
from core.audit import (
    challenge,
    claim_answer,
    invariants,
    near_miss,
    search_card,
    testability,
    zone_hold,
)
from core.audit.context import ContextLine, build_context
from core.audit.record_search import RecordSearch
from core.casework.cloud import SENT
from core.contracts import (
    Assumption,
    AssumptionKind,
    CheckOutcome,
    ClaimPart,
    EvidenceItem,
    EvidenceStatus,
    PartAction,
    ProvenanceTier,
    Stance,
    Verdict,
    VerdictDecision,
    display_tier,
)
from core.enrich.records import KIND_BY_PREFIX
from core.hypotheses import explain
from core.ingest import forwarded, tested
from core.report import claim_words, why
from core.report.fmt import e, q, typed
from core.report.html import (
    STANCE_LABEL,
    claim_format_notices,
    format_notice,
    forwarded_warning,
    item_note,
    labelled_by,
    mixed_app_note,
    rationale_html,
    record_line,
    review_label,
    said,
    signoff_html,
    stand_in_banner,
)
from core.report.hypotheses import alternatives_html
from core.report.names import Names, plain_ids
from core.report.paired import claim_line
from core.report.selection import anchor as selection_anchor
from core.report.selection import claim_note, sender_words
from core.review import as_shown, reworded
from core.review import flags as F
from core.review import withheld as W
from core.review.status import (
    AGAINST,
    AGENT_STEP,
    CONTRADICTION_FOUND,
    GAP_TOPICS,
    NO_ANSWER_MORE,
    NOT_TESTED,
    OWNER_ONLY,
    SUPPORTED_CHECKED,
    SUPPORTED_EXPERT,
    ClaimState,
    _agent,
    agent_fail_step,
    case_holdings,
    changes_said,
    claim_name,
    claim_sort_key,
    claim_state,
    claim_states,
    no_answer_line,
    queue,
)
from core.selection.audit import selection_audit
from core.selection.paired import paired_check
from ui import records as screen_records
from ui.css import PAGE_CSS
from ui.icons import icon
from ui.parts import were_made
from ui.theme import FONT_CSS, MARK, THEME_CSS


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
        cloud_used: bool | None = False,
        case_key: str = "",
        stand_in: str = "",
        account: bool = False,
        changed: frozenset[str] = frozenset(),
        flash_link: tuple[str, str] | None = None,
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
        # the words and address of the one link the message may hold: a way back, or on
        self.flash_link = flash_link
        self.case_name = case_name
        self.notice = notice  # HTML from the app, shown on every page while a job runs
        self.busy = busy  # an audit is running: no re-run of the verdicts
        self.many_cases = many_cases  # the screen was started on a cases folder
        self.path = path  # the page's own path, to mark its tab
        self.cloud = cloud  # the open case runs its model steps on the cloud model
        self.cloud_used = cloud_used  # a question of it was sent there; None when not known
        # the folded demo or test-run banner (stand_in_note), on every page of the case
        self.stand_in = stand_in
        self.kept = ""  # HTML: what a form of this page held that was just refused, to copy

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

    def _where_the_ai_runs(self) -> str:
        """In the bar: the cloud in use now, else whether it ever was. Every case page has it."""
        if self.cloud or self.cloud_used:
            title, says = (
                ("One question at a time goes to Anthropic", "Fast: Opus")
                if self.cloud
                else (SENT, "Cloud AI used")
            )
            return f"<a class='pill' href='/setup?open=model#cloud' title='{title}'>{says}</a>"
        if self.cloud_used is None:
            return ""
        return (
            "<span class='pill' title='Every model step runs on this computer'>"
            "On this computer</span>"
        )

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
            more = ""
            if self.flash_link:
                words, href = self.flash_link
                more = f' <a href="{e(href)}">{e(words)}</a>'
            cls = "flash toast err" if err else "flash toast"
            flash = f'<div class="{cls}" role="status">{e(msg)}{more}</div>'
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
            + self._where_the_ai_runs()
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
            f"{notice}{flash}{self.kept}{self.stand_in}{banner}{body}</main>"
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


def decided_since(conn: sqlite3.Connection, run: dict) -> list[str]:
    """What the expert decided after the shown run that running the rules again takes in, each
    kind in words with its count ("2 evidence decisions"); empty when there is nothing of it. What
    only a full audit takes in is not here (core/review/status.py changed_since_audit)."""
    later = conn.execute(
        "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind = 'expert'"
        " AND decided_at_utc > ?",
        (run["started_at_utc"],),
    ).fetchone()[0]
    # a confirmed failed check, or a rejection that undoes one, the claim page marks stale
    answered = _agent(conn, run)
    agent, near = len(answered.confirmed_after), len(answered.near_after)
    what = []
    if later:
        what.append(f"{later} evidence decision{'' if later == 1 else 's'}")
    if agent:
        what.append(f"a failed-check decision on {agent} claim{'' if agent == 1 else 's'}")
    if near:
        what.append(f"an answer on a near miss on {near} claim{'' if near == 1 else 's'}")
    return what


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
    said, what = changes_said(conn, run), decided_since(conn, run)
    if run.get("partial") or page.busy:
        return "".join(out)
    if said:  # a re-run would decide on checks that read what has changed: none is offered
        primary = " primary" if page.expert else ""
        out.append(
            f"<div class='banner'><strong>Verdicts are out of date.</strong> {e(said[:1].upper())}"
            f"{e(said[1:])} after the last audit. Re-running the verdicts is not enough: only an "
            f"audit looks up the records again.<p><a class='button{primary}' "
            "href='/setup?open=run#run'>Go to Run the audit</a></p></div>"
        )
    elif what:
        primary = " class='primary'" if page.expert else ""
        out.append(
            "<div class='banner'><strong>Verdicts are out of date.</strong> "
            f"{were_made(what)} after the last verdict run. Re-run the verdicts to apply "
            "them. "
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


def format_notices(conn: sqlite3.Connection) -> str:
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


# ---------------------------------------------------------------- queue


# the Supported verdicts someone or the code checks stand behind: an expert, the deterministic
# checks, counsel. Never v-supai (the AI reviewer).
EARNED_CSS = ("v-sup", "v-supchk", "v-supcou")


def _earned(st: ClaimState) -> bool:
    """The claim's Supported verdict has earned the support green: an expert, counsel or the
    code checks stand behind it, and nothing it rests on changed after the run (ClaimState.stale:
    an expert's decision on one of its items or on an agent's failed check, an edit to the claim
    text, or anything else the audit reads, core/review/status.py changed_since_audit). An
    expert's override is held to the same test, because the "What has to be true" lines under it
    read "Not current" after such a change. A re-run of the rules, or a new audit where it needs
    one, makes the verdict current again."""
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
    A verdict the expert confirmed or set is done, whatever else the claim holds, until a later
    change makes it stale. Every page counts these claims and no others (Standing.waiting)."""
    if st.decision is None or st.incomplete or pipeline.RULES_PENDING_REASON in st.decision.reasons:
        return False  # no verdict was decided: Not audited, like _group()
    if st.verdict_reviewed and not st.stale:
        return False
    return (
        st.priority <= NEEDS_YOU
        or st.css == "v-supai"
        or st.ai_dismissed > 0
        or st.not_current  # its verdict waits on a re-run or on a new audit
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


# what a Contradicted verdict can rest on, as _basis has it and as a sentence says it
BY_NEAR_MISS, BY_COUNSEL = "a near miss an expert confirmed", "records counsel accepted"
BY_EXPERT = "records an expert accepted"
_IN_A_SENTENCE = {
    "records check failed": "a check of the phone records",
    "near miss confirmed by an expert": BY_NEAR_MISS,
    "expert-accepted records": BY_EXPERT,
}
GROUNDS = (*_IN_A_SENTENCE.values(), BY_COUNSEL)
# the two always said by name: a near miss can be a claim's own date, which no phone record speaks
# against, and what counsel accepted is no expert's opinion
BY_NAME = (BY_NEAR_MISS, BY_COUNSEL)


def grounds(st: ClaimState) -> tuple[str, ...]:
    """What a Contradicted verdict rests on, in a sentence's words and the order of GROUNDS. Of the
    records someone accepted only those the verdict cites are named, because one against a part
    that is not key decides nothing (rule 1); what only counsel accepted is named as that. Empty
    for a verdict an expert set, and for one an older version of the rules decided on something
    they no longer decide on."""
    basis, d = _basis(st), st.decision
    cited = {x.status for x in st.evidence if d is not None and x.id in d.cited_evidence_ids}
    by = [words for topic, words in _IN_A_SENTENCE.items() if topic in basis]
    if BY_EXPERT in by and EvidenceStatus.ACCEPTED not in cited:
        by.remove(BY_EXPERT)
    if (
        d is not None
        and d.verdict == Verdict.CONTRADICTED
        and d.override_note is None
        and EvidenceStatus.COUNSEL_ACCEPTED in cited
    ):
        by.append(BY_COUNSEL)
    return tuple(by)


def goes_against(each: Sequence[ClaimState]) -> str:
    """What these Contradicted claims rest on, in one sentence that holds for each of them. With a
    claim among them whose ground was taken back since its verdict, a check and what an expert
    accepted are said as the records in general."""
    rests = {words for st in each for words in grounds(st)}
    by = [words for words in GROUNDS if words in rests]
    if not all(map(grounds, each)):
        by = ["the phone records", *(words for words in by if words in BY_NAME)]
    said = f"{', '.join(by[:-1])}, or {by[-1]}," if len(by) > 1 else by[0]
    goes = "goes" if by[0].startswith("a ") else "go"
    whose = "the claim" if len(each) == 1 else "each claim"
    return f"{said[0].upper()}{said[1:]} {goes} against a key part of {whose}."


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
    elif st.untested and not st.verdict_reviewed:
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
    if not st.edited_after_run and (st.decided_after_run or st.not_current):
        todo.append("Waits on a new audit" if st.needs_audit else "Waits on a re-run")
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
        (sum(1 for st in rows if st.not_current), "not current"),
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
            f"<p class='lede'>{proposed} claim{'s' if proposed != 1 else ''} the AI "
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


def _seen(what: str) -> str:
    """What the page shows of the thing a form decides (core/review/as_shown.py), sent with it."""
    return f"<input type='hidden' name='seen' value='{what}'>"


def _decide_form(page: Page, item: EvidenceItem, seen: str, decided: bool, back: str) -> str:
    reopen = "<button type='submit' name='status' value='open'>Reopen</button>" if decided else ""
    return page.form(
        "/evidence/decide",
        f"<input type='hidden' name='id' value='{e(item.id)}'>{_seen(seen)}"
        "<input type='text' class='wide' name='reason' required maxlength='500' "
        "placeholder='Reason' aria-label='Reason'><br>"
        "<button type='submit' name='status' value='accepted'>Accept</button>"
        "<button type='submit' name='status' value='dismissed'>Dismiss</button>" + reopen,
        back=back,
        anchor=item.id,
    )


def _confirm_form(page: Page, item: EvidenceItem, seen: str, back: str) -> str:
    """Rule 1b's finalizing step: one click accepts the contradiction with the expert's reason
    and re-runs the verdicts, so the claim becomes contradicted at once."""
    return page.form(
        "/evidence/confirm",
        f"<input type='hidden' name='id' value='{e(item.id)}'>{_seen(seen)}"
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
    if (kind, status) == ("expert", "open") and (again := reworded.asked_again(conn, item.id)):
        return _asked_again(again)
    words = f": \u201c{said(reason)}\u201d" if reason and reason.strip() else ""
    if kind == "counsel":
        # work product for the lawyer, never an expert's acceptance
        what = {"counsel_accepted": "Accepted", "open": "Reopened"}[status]
        name = typed(str(who).removeprefix("counsel:"))
        return f"{what} by counsel {name}, not an expert{words}"
    what = {"accepted": "Accepted", "dismissed": "Dismissed", "open": "Reopened"}[status]
    return f"{what} by {typed(str(who).removeprefix('expert:'))}{words}"


def _asked_again(again: reworded.Again) -> str:
    """Why an item its claim's rewording reopened waits again: what was done to the claim, the
    decision it had, and what the claim read then."""
    name = typed(again.who.partition(":")[2])
    who = {"ai": "the AI reviewer", "counsel": f"counsel {name}, not an expert,"}
    why = f": \u201c{said(again.reason)}\u201d" if again.kind != "ai" else "."
    return (
        f"Asked again, because {again.since} after {who.get(again.kind, name)} {again.did} this"
        f"{why} {claim_then(again)}"
    ).strip()


def claim_then(again: reworded.Again) -> str:
    """What the claim said when an earlier decision was made; "" when that was not logged."""
    said_ = [f"The claim read then: \u201c{q(again.text)}\u201d"] if again.text else []
    if again.claim_type:
        said_.append(f"It was listed as {e(again.claim_type.replace('_', ' '))} then.")
    return " ".join(said_)


def _neighbours(lines: list[ContextLine]) -> int:
    """The messages drawn around a record: its thread's lines other than the record's own."""
    return sum(1 for ln in lines if not ln.is_target)


def _kind_word(record_id: str) -> str:
    """What a row calls its record when it points at another item for the same one: a call or
    an attachment is never called a message."""
    return KIND_BY_PREFIX.get(record_id.split(":", 1)[0], "record")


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
    if reworded.asked_again(conn, item.id):
        return "<span class='badge b-todo'>Asked again</span>"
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
            _confirm_form(page, item, as_shown.of_item(conn, st, item.id), back)
            if confirm
            else _decide_form(
                page,
                item,
                as_shown.of_item(conn, st, item.id),
                # asked again, it is open already: there is nothing to reopen
                st.last_reviewer.get(item.id) == "expert"
                and reworded.asked_again(conn, item.id) is None,
                back,
            )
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
                + "<p class='ev-sub'>Change your decision</p>"
                + _decide_form(page, x, as_shown.of_item(conn, st, x.id), True, back)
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
        verdict.append(signoff_html(conn, d))
    verdict.append("</section>")
    head.append("".join(verdict))

    # ---- the evidence: open items go to the viewer, decided ones under the checklist
    lead: list[str] = []
    ev: list[str] = []  # what is neither an item nor under a line
    under: dict[str, list[str]] = {}
    claim_flags = F.active_flags(conn, c.id)
    flagged = {f.evidence_id for f in claim_flags if f.evidence_id}
    groups = _groups(st)
    searched = search_card.shown(conn, pipeline.view_run(conn), c.id)  # None: it did not run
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
    if st.unlabeled:
        # ClaimState.settled_by_check: the run's own note names a rule and a command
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
        ev.append(f"<p class='muted'>{e(st.settled_by_check)} {pointer}</p>")
        ev.append(_failed_check_records(conn, st, nested=None if beside else under))
    elif count_records:
        ev.append(
            "<p class='muted'>The count of the phone's records does not match the number the claim "
            "states, so the verdict rules contradict it. These are the records that were counted. "
            "The items to review do not show them all.</p>"
        )
        ev.append(_failed_check_records(conn, st, None if beside else under, counts))
    if st.no_answer:
        ev.append(_no_answer_block(conn, st))
    if st.untested:
        ev.append(_not_tested_block(conn, st))
        ev.append(
            _claim_words(conn, st, bool(searched) and any(x["ok"] for x in searched.searches))
        )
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
        not groups
        and not st.no_answer
        and not st.untested
        and not (st.unlabeled and failed_cited)
        and not count_records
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
    rest = [_claim_search_card(page, conn, st, searched, sources, back), decided_html, note]
    if any(ev):
        rest.append("<h2 id='evidence'>Evidence</h2>")
        rest.extend(ev)
    alts = _alternatives(conn, st)
    if alts and not alts.startswith("<details"):  # a note that they wait for an audit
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


def _claim_words(conn: sqlite3.Connection, st: ClaimState, searched: bool = False) -> str:
    """For an untested claim: the parts Mabillon picks out of its words, and the rest
    (core/report/claim_words.py). Display only: no record is searched and nothing is stored.
    With searched, the claim search looked through the records, and its card says what it found."""
    words = claim_words.read(conn, st.claim)

    def parts(of: tuple[str, ...]) -> str:
        return "; ".join(
            f'"{q(x[1:-1])}"' if len(x) > 2 and x[0] == x[-1] == '"' else q(x) for x in of
        )

    out = []
    if words.picked:
        out.append(
            f"<p><b>Names, phone numbers, dates, times, apps and quoted words:</b> "
            f"{parts(words.picked)}</p>"
        )
    else:
        out.append(
            "<p>Mabillon could not pick out any name, phone number, date, time, app or quoted "
            "words in this claim. It may still name some.</p>"
        )
    if words.rest:
        out.append(
            f"<p><b>Other words in the claim, which it did not pick out:</b> {parts(words.rest)}"
            "</p>"
        )
    out.append(
        "<p>All of these words are the claim's own, not findings. "
        + (
            "This list does not say whether any of them is right.</p>"
            if searched
            else "Mabillon did not check whether any of them is right or is in the files.</p>"
        )
    )
    return (
        (
            "<p>The AI then searched the records for it: see <a href='#claim-search'>What the AI "
            "found for this claim</a>.</p>"
            if searched
            else "<p>No record settles this claim, so none is shown here.</p>"
        )
        + "<details class='why-tech claim-words'><summary>What Mabillon picked out of this claim"
        f"</summary>{''.join(out)}</details>"
    )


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


NO_TEXT = "<span class='muted'>(no text)</span>"


def _no_answer_block(conn: sqlite3.Connection, st: ClaimState) -> str:
    """The records the AI gave no usable answer about, for the examiner to read: nothing else on
    the page says that the audit asked about them and learned nothing."""
    ids, more = st.no_answer_shown
    sources = screen_records.Sources(conn)
    rows = screen_records.record_rows(conn, ids, strip=True, sources=sources)
    how = screen_records.note(rows, sources)
    lis = []
    for row in rows:
        text = invariants.record_text(conn, row.record_id) or ""
        to = _conversation_link(row)
        lis.append(
            f"<li>{q(text) if text.strip() else NO_TEXT} · "
            + screen_records.line(conn, row.record_id, sources, quoted=text, row=row)
            + (f" · <a href='{e(to)}'>Open it in its conversation</a>" if to else "")
            + "</li>"
        )
    if more:
        lis.append(f"<li>{e(NO_ANSWER_MORE.format(n=more))}</li>")
    return (
        f"<div class='no-answer'><p>{e(no_answer_line(len(st.no_answer)))}</p>"
        + (f"<p class='muted cited-note'>{how}</p>" if how else "")
        + f"<ul>{''.join(lis)}</ul></div>"
    )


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
        + "".join(f"<li>{why.reason_html(names.cite, r)}</li>" for r in d.reasons)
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


_IN_QUOTES = re.compile(r"[\"“]([^\"“”]+)[\"”]")


def _model_words(text: str) -> str:
    """The claim search's own sentence. The words it quotes, which code found in the claim or a
    record, are cited text; the rest is the model's."""
    out, at = [], 0
    for m in _IN_QUOTES.finditer(text):
        out += [e(text[at : m.start()]), f"&ldquo;{q(m[1])}&rdquo;"]
        at = m.end()
    return "".join([*out, e(text[at:])])


def _finding_words(part: claim_answer.Part, accepted_by: str = "") -> str:
    """What the search found of a part, as HTML: the AI's reading until an examiner accepts it,
    then their finding, under their name (`accepted_by`, HTML)."""
    c, once = part.confirm, ""
    if part.finding == "confirm" and c is not None:
        if c.account:
            once = f", once you confirm that {q(c.account)} is {q(c.person)}"
        else:
            once = f", once you confirm that {q(c.phone)} was on {q(c.zone)} time"
    differs = part.finding == "differs"
    if part.finding == "open":
        return "The AI did not settle this from these files"
    if accepted_by:
        now = "The records say something else" if differs else "The records show this"
        return f"{now}{once}. Accepted by {accepted_by}"
    return f"The AI reads this as {'different' if differs else 'shown'}{once}"


# Why a claim that was searched has no parts to show (core/audit/claim_search.py Outcome).
NO_ANSWER = {
    "refused": "The model gave no answer that passes code's checks, so there is nothing to read.",
    "no room": "This claim and the case's phones, people and apps leave the model no room to read "
    "a search, so it was not searched to an end.",
    "unfinished": "The search of this claim has no answer: it is still running, or it stopped "
    "before it ended.",
}


def _claim_search_card(
    page: Page,
    conn: sqlite3.Connection,
    st: ClaimState,
    x: search_card.Shown | None,
    sources: screen_records.Sources,
    back: str,
) -> str:
    """What the claim search proposed for this claim, part by part, for the examiner to decide
    one at a time (rule 5, rules 0.12.0). The card shows no verdict of its own: the rules give one
    from the decisions. Each record is drawn by code from the case, never from the model's words."""
    if x is None:
        return ""
    by = f" by {e(x.model)}" if x.model else ""
    parts = "".join(_claim_part(page, conn, st, x, p, sources, back) for p in x.parts)
    n = sum(bool(a["ok"]) for a in x.searches)  # one that could not run searched nothing
    lead = (
        f"<p>Proposed{by} after {n} search{'' if n == 1 else 'es'} of the phone records. Read the "
        "records, then decide each part. Check who did it, every number and every &ldquo;not&rdquo;"
        ": Mabillon&#x27;s own checks do not catch every misreading. <strong>Nothing counts until "
        "you decide it, and the claim needs every part shown and accepted.</strong></p>"
        if x.parts
        else f"<p>{e(NO_ANSWER.get(x.outcome, NO_ANSWER['unfinished']))}</p>"
    )
    if x.stopped:
        lead += (
            "<p class='warn'><strong>This answer no longer counts.</strong> The claim or a record "
            "it cites changed since, or code's checks now refuse it. The next audit searches "
            "again.</p>"
        )
    asked = "".join(f"<li>{search_card.search_words(a, q)}</li>" for a in x.searches)
    files = "".join(f"<li>{q(sources.get(sid)[0])}: {e(holds)}.</li>" for sid, holds in x.files)
    return (
        "<section class='agent' id='claim-search'>"
        "<h2>What the AI found for this claim</h2>"
        "<p><span class='badge b-agent'>inferred: the model's proposal</span></p>"
        f"{lead}"
        + (f"<ol class='cs-parts'>{parts}</ol>" if parts else "")
        + _same_event_form(page, st, x, back)
        + f"<details class='more'><summary>What was searched ({n} "
        f"search{'' if n == 1 else 'es'})</summary><ul>{asked or '<li>nothing</li>'}</ul>"
        "<p>The files searched. A record that is not in them may still have existed:</p>"
        f"<ul>{files}</ul></details></section>"
    )


def _kept_under(conn: sqlite3.Connection, ids: list[str]) -> list[tuple[str, str]]:
    """The cited messages whose recipient is known by the id of their chat alone, each with that
    account."""
    sql = (
        "SELECT 1 FROM messages m WHERE id = ? AND direction = 'outgoing' AND NOT EXISTS"
        " (SELECT 1 FROM message_recipients r WHERE r.message_id = m.id)"
    )
    blank = any(conn.execute(sql, (i,)).fetchone() for i in ids)
    return RecordSearch(conn).kept_under(ids) if blank else []


def _claim_part(
    page: Page,
    conn: sqlite3.Connection,
    st: ClaimState,
    x: search_card.Shown,
    p: search_card.ShownPart,
    sources: screen_records.Sources,
    back: str,
) -> str:
    part, anchor, d = p.part, f"claim-part-{p.n}", p.decided
    accepted = d is not None and d.action is PartAction.ACCEPT
    found = _finding_words(part, typed(screen_records.by(d.reviewer)) if accepted else "")
    reason = f" Reason: {said(d.reason)}" if accepted and d.reason else ""
    why = f"{'The AI&#x27;s reason: ' if accepted else ''}{_model_words(part.why)}"
    out = [
        f"<li id='{anchor}'><h3>{q(part.words)}</h3>",
        f"<p><strong>{found}.</strong>{reason}</p><p>{why}</p>"
        if accepted
        else f"<p><strong>{found}.</strong> {why}</p>",
    ]
    if part.confirm is not None:
        out.append(f"<p>What points to it: {_model_words(part.confirm.because)}</p>")
    ids = [r.id for r in part.records]
    kept = _kept_under(conn, ids) if part.finding != "open" else []
    if ids:
        # beside every part, also where the part above cites the same records: reading them there
        # is the check on the AI's reading. Each row says its own file, tier and place: nothing is
        # said once above the table
        rows = screen_records.record_rows(conn, ids, sources=sources)
        same = screen_records.Shared(None, None, None)
        out.append(screen_records.table(rows, sources, same=same))
    for rid, account in kept if ids else ():
        out.append(
            f"<p class='muted'>{q(rid)} names no recipient. It stands in the chat stored under "
            f"this account: {q(account)}. That shows it was sent to that account, not that anyone "
            "received or read it.</p>"
        )
    if part.searches:
        used = "; ".join(
            search_card.search_words(
                {"search": s.search, "filters": s.filters, "found": s.found}, q
            )
            for s in part.searches
        )
        out.append(f"<p class='muted'>Rests on what code found for {used}.</p>")
    if part.finding == "open" and not ids and not part.searches:
        out.append(
            "<p class='muted'>No record the search found settles this. If it is an opinion, a "
            "conclusion or an argument, no phone record could show it.</p>"
        )
    out += _part_waits(conn, p.read)
    if p.outdated and not x.stopped:
        out.append(
            "<p><strong>This part needs a new decision.</strong> One was made before something it "
            "rests on, or waits for, changed in the case. That one no longer counts.</p>"
        )
    out += _part_decided(p)
    if not x.stopped:
        out.append(_part_forms(page, st, x, p, back, anchor))
    return "".join(out) + "</li>"


ZONES_AT = "/setup?open=files#files"


def _part_waits(conn: sqlite3.Connection, p: ClaimPart) -> list[str]:
    """What an expert still has to settle elsewhere in the case before this part can count, and
    where. Accepting the part settles none of it."""
    names, out = Names(conn), []
    if p.confirm and p.confirm.held_by is None:
        phone = q(names.name(p.confirm.subject))
        if p.confirm.subject in {d for (d,) in conn.execute("SELECT id FROM devices")}:
            out.append(
                f"<p><strong>Waits for the phone's time zone.</strong> Give {phone} its "
                f"zone on <a href='{ZONES_AT}'>Set up and run</a>.</p>"
            )
        else:
            out.append(
                "<p><strong>Waits for you to confirm whose account it is.</strong> Accepting the "
                "part does not do that. Link the account to the person on "
                "<a href='/identities'>Identities</a>.</p>"
            )
    if p.untied_people:
        who = ", ".join(q(x) for x in p.untied_people)
        out.append(
            f"<p><strong>Waits for a confirmed link.</strong> It names {who}, and nobody has tied "
            "that name to an account or phone on these records. Do it on "
            "<a href='/identities'>Identities</a>; a person the case lacks is added on "
            "<a href='/setup'>Set up and run</a>.</p>"
        )
    if p.zones_unknown:
        from ui import zone_question  # it imports this module

        at = f"/#{ZONE_QUESTION}" if zone_question.unanswered(conn) else ZONES_AT
        on = ", ".join(q(names.name(d)) for d in p.zones_unknown)
        out.append(
            f"<p><strong>Waits for a time zone.</strong> It names a time or a day, and the zone of "
            f"{on} is not settled. <a href='{at}'>Settle it</a>.</p>"
        )
    return out


SAYS = {
    "shown": "The records show this",
    "differs": "The records say something else",
    "open": "The records do not settle this",
}


def _part_decided(p: search_card.ShownPart) -> list[str]:
    """The decision that stands on a part, with the expert's own words as theirs. An acceptance
    is told beside the finding it accepts (_finding_words)."""
    d = p.decided
    if d is None or d.action is PartAction.ACCEPT:
        return []
    did = "Rejected"
    if d.action is not PartAction.REJECT and d.finding is not None:
        did = f"&ldquo;{SAYS[d.finding.value]}&rdquo;, decided"
    why = f" Reason: {said(d.reason)}" if d.reason else ""
    return [f"<p><strong>{did} by {typed(screen_records.by(d.reviewer))}.</strong>{why}</p>"]


def _part_forms(
    page: Page,
    st: ClaimState,
    x: search_card.Shown,
    p: search_card.ShownPart,
    back: str,
    anchor: str,
) -> str:
    """The decisions an expert can make on a part. A part the search left open has nothing to
    accept: only the expert's own finding, with their reason, closes it."""
    d, finding = p.decided, p.part.finding
    hidden = (
        f"<input type='hidden' name='claim' value='{e(x.claim_id)}'>"
        f"<input type='hidden' name='part' value='{e(p.read.id)}'>"
        f"{_seen(as_shown.of_part(st, p))}"
    )

    def button(value: str, words: str) -> str:
        return (
            f"<button type='submit' name='decision' value='{value}' "
            f"aria-label='{words}: part {p.n}'>{words}</button> "
        )

    def form(fields: str) -> str:
        return page.form("/claim-search/decide", hidden + fields, back=back, anchor=anchor)

    quick = ""
    if finding != "open":
        quick = (
            "<input type='text' class='wide' name='reason' maxlength='500' "
            f"placeholder='Reason (optional)' aria-label='Reason for part {p.n} (optional)'><br>"
        )
        if d is None or d.action is not PartAction.ACCEPT:
            quick += button("accept", "Accept")
        if d is None or d.action is not PartAction.REJECT:
            quick += button("reject", "Reject")
        quick = form(quick)
    cited = dict.fromkeys(r.id for y in x.parts for r in y.part.records)
    says = "".join(
        f"<option value='{v}'>{e(words)}</option>" for v, words in SAYS.items() if v != finding
    )
    on = "".join(
        f"<option value='{e(r)}'>{e(_kind_word(r))} {e(r.rsplit(':', 1)[-1])}</option>"
        for r in cited
    )
    own = form(
        f"<label>What the records say <select name='says'>{says}</select></label> "
        + (
            f"<label>Record it rests on <select name='on_record'><option value=''>none"
            f"</option>{on}</select></label><br>"
            if on
            else "<br>"
        )
        + "<input type='text' class='wide' name='reason' required maxlength='500' "
        f"placeholder='Your reason, in at least three words' aria-label='Your reason for part "
        f"{p.n}'><br>" + button("overrule", "Record my own finding")
    )
    own = f"<details><summary>Decide it yourself</summary>{own}</details>"
    if d is None:
        return quick + own
    return (
        "<details><summary>Change this decision</summary>"
        f"{form(button('reopen', 'Take it back'))}{quick}{own}</details>"
    )


def _same_event_form(page: Page, st: ClaimState, x: search_card.Shown, back: str) -> str:
    """Rule 5's one question, asked only when nothing but the link between the parts' records is
    missing, or to change the answer."""
    if not x.asks_same_event:
        return ""
    ids = " ".join(p.read.id.rsplit("|", 1)[1] for p in x.parts)
    fields = (
        f"<input type='hidden' name='claim' value='{e(x.claim_id)}'>"
        f"<input type='hidden' name='parts' value='{e(ids)}'>{_seen(as_shown.of_question(st, x))}"
        "<input type='text' class='wide' name='reason' maxlength='500' "
        "placeholder='Reason (optional)' aria-label='Reason (optional)'><br>"
        "<button type='submit' name='same' value='yes'>Yes, the same event</button> "
        "<button type='submit' name='same' value='no'>No</button>"
    )
    form = page.form("/claim-search/same-event", fields, back=back, anchor="same-event")
    told, a = "", x.same_event
    if a is not None:
        why = f" Reason: {said(a.reason)}" if a.reason else ""
        told = (
            f"<p><strong>{'Yes' if a.same else 'No'}, by {typed(screen_records.by(a.reviewer))}."
            f"</strong>{why}</p>"
        )
        form = f"<details><summary>Change the answer</summary>{form}</details>"
    return (
        "<div id='same-event'><h3>Are these records about the same event?</h3>"
        "<p>The parts rest on separate records, and no record says that they belong together.</p>"
        f"{told}{form}</div>"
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


# the phone-zone question (core/audit/zone_hold.py, signed 2026-12-25; ui/zone_question.py): its
# anchor on the Case overview, where the claim page links to it
ZONE_QUESTION = "zone-question"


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
            f"{st.changed} changed after this audit, so they show again after the next one.</p>"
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
    seen = _seen(as_shown.of_verdict(st))
    own = st.decision is not None and st.decision.override_note is not None
    stays = " Confirming an override keeps it one, with its note." if own else ""
    return (
        "<p class='muted'>A confirmation or override applies to this run's verdict. After "
        "re-running the verdicts, confirm again. Supported needs supporting evidence you "
        f"accepted on this claim, which the verdict then cites.{stays}</p>"
        + page.form(
            "/verdict",
            f"<input type='hidden' name='claim' value='{cid}'>{seen}"
            "<input type='hidden' name='action' value='confirm'>"
            "<input type='text' class='wide' name='note' maxlength='500' "
            "placeholder='Note (optional)'><br><button type='submit'>Confirm this verdict</button>",
            back=back,
            anchor="verdict",
        )
        + page.form(
            "/verdict",
            f"<input type='hidden' name='claim' value='{cid}'>{seen}"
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
