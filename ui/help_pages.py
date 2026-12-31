"""The Help page (/help): what to do next, answers to the questions a reviewer asks, the nine steps,
what every word means (ui/help_words.py), and how to report a problem.

It opens with or without a case. With one open, it says where that case stands (ui/standing.py),
links the answers to the case's own pages, and counts what the case sent to the cloud; without
one, those lines drop out. Find (?q=) looks through the questions, the answers and the words here,
on the server, and stores nothing. ?words=1 is every word open on one page, to print.

The bug report (core/support/bug_report.py) is shown in full before it is saved, so the
examiner reads exactly what would leave the computer. Mabillon sends nothing itself.
"""

from __future__ import annotations

import html
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

from core import build
from core.audit._local_model import SENT_ACTION
from core.audit.rules import RULE_VERSION
from core.casework.cases import Ready
from core.ingest import tested
from core.report.fmt import e, said
from core.report.html import REPORT_VERSION
from core.review import flags as F
from core.review.status import ClaimState, claim_sort_key
from core.support import bug_report
from core.support.contact import SUPPORT_EMAIL, SUPPORT_IS_PLACEHOLDER
from ui import help_words as W
from ui import parts as k
from ui import standing as S
from ui import zone_question
from ui.icons import icon
from ui.pages import (
    GROUNDS,
    PRIMARY_TABS,
    TAB_GROUPS,
    Page,
    _vcls,
    _verdict_group,
    _verdict_icon,
    grounds,
    link,
)

PURPOSE = "What to do next, what a word means, and how to reach us."
FIND = "Find a word or a question"
FIND_MAX = 100  # characters kept of what someone typed there
ANSWERS_OPEN = 3  # Find draws up to this many answers open; more stay shut, to read down


# ---------------------------------------------------------------- the open case


@dataclass(frozen=True)
class Here:
    """What the open case adds to Help."""

    st: S.Standing
    sent: int  # its requests to the cloud, as its audit log holds them
    flags: tuple[tuple[str, int], ...]  # the kinds of flag that stand, and how many of each


def here(conn: sqlite3.Connection, ready: Iterable[Ready], *, busy: bool) -> Here:
    sent = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action = ?", (SENT_ACTION,)
    ).fetchone()[0]
    kinds = Counter(f.kind for f in F.active_flags(conn))
    return Here(S.standing(conn, ready, busy=busy), int(sent), tuple(sorted(kinds.items())))


# ---------------------------------------------------------------- the pages


def help_page(
    page: Page,
    report_text: str | None,
    withheld: str | None,
    case_open: bool,
    here: Here | None = None,
    back: str = "",
) -> str:
    """The whole of Help. report_text: the bug report as it would be saved; None when it was
    withheld, and `withheld` says why. here: the open case; None when none is open, or when the
    one that is cannot be read. back: the link to the page Help was opened from (way_back)."""
    asked = "".join(
        f"<h2>{e(title)}</h2>{k.folds(*(_question(x) for x in each))}"
        for title, each in _questions(here)
    )
    words = "".join(
        k.fold(_group_names(g), _group_words(g), open=g.open, id=f"g-{g.key}") for g in W.GROUPS
    )
    return page.wrap(
        "Help",
        "<div class='pg-help'>"
        + _head(_stands(page, here.st) if here is not None else "", back)
        + f"<div class='hlp-top'><div>{asked}</div>"
        f"<div class='hlp-stay'><h2>The nine steps of a case</h2>{_steps(here)}</div></div>"
        "<section class='hlp-sec' id='words'>"
        + k.group(
            "What the words mean",
            W.COUNT,
            "The words the pages and the report use, one or two sentences each.",
            end="<a href='/help?words=1'>All words, to print</a>",
        )
        + f"<div class='k-folds'>{words}</div></section>"
        + _problem(report_text, withheld, case_open, here)
        + _about()
        + "</div>",
    )


def words_page(page: Page) -> str:
    """Every word with its meaning, all open, to read through or to print."""
    head = k.head(
        "What the words mean",
        "The words the pages and the report use, one or two sentences each. To print them, press "
        "Cmd+P on a Mac or Ctrl+P on Windows.",
        back=k.back("/help#words", "Help"),
    )
    groups = "".join(
        f"<h2>{e(g.title)}</h2><div class='k-card'>{_group_words(g, alone=True)}</div>"
        for g in W.GROUPS
    )
    return page.wrap("What the words mean", f"<div class='pg-help'>{head}{groups}</div>")


def found_page(page: Page, typed: str, here: Here | None = None) -> str:
    """What Help says about the words someone typed: the questions first, then the words."""
    look = _looked_for(typed)
    every = [x for _, each in _questions(here) for x in each]
    questions = _ranked(look, ((x, x.ask, f"{_plain(x.answer)} {x.also}") for x in every))
    words = _ranked(
        look, (((w, g), w.name, f"{w.means} {w.also}") for g in W.GROUPS for w in g.words)
    )
    counted = [
        k.count(len(hits), one) for hits, one in ((questions, "question"), (words, "word")) if hits
    ]
    what = k.listed(counted) or "No question and no word"
    everything = "<a href='/help'>Show all of Help</a>"
    out = [_head(k.state(f"{what} for “{said(typed)}”", everything), value=typed)]
    if questions:
        opened = len(questions) <= ANSWERS_OPEN
        out.append(f"<h2>Questions</h2>{k.folds(*(_question(x, opened) for x in questions))}")
    if words:
        rows = _word_list((_word(w, g.title) for w, g in words), bare=True)
        out.append(f"<h2>Words</h2><div class='k-card'>{rows}</div>")
    if not counted:
        claims = (
            " To find a claim by its name or wording, use <a href='/claims'>Claims</a>."
            if here is not None
            else ""
        )
        out.append(
            f"<p>Help looked in its {k.count(len(every), 'question')}, their answers and its "
            f"{k.count(W.COUNT, 'word')}. Try one word, such as curated.{claims}</p>"
        )
    return page.wrap("Help", f"<div class='pg-help'>{''.join(out)}</div>")


# ---------------------------------------------------------------- the top of Help


def _head(stands: str, back: str = "", value: str = "") -> str:
    """The title and what Help is for, beside Find and the way to the page's other parts."""
    return (
        "<header class='k-head'>"
        + (f"<div class='k-back'>{back}</div>" if back else "")
        + f"<div class='k-title'><div><h1>Help</h1><p class='k-purpose'>{PURPOSE}</p></div>"
        f"<div class='hlp-seek'>{k.find('/help', FIND, value, FIND, limit=FIND_MAX)}"
        "<nav class='hlp-on' aria-label='On this page'>"
        "<a href='/help#words'>What the words mean</a>"
        "<a href='/help#bug-report'>Report a problem</a>"
        "<a href='/help#about'>About</a></nav></div></div>"
        f"{stands}</header>"
    )


def _stands(page: Page, st: S.Standing) -> str:
    """How the open case stands, and the one button to its next step, as Case overview puts it."""
    if not page.expert:  # every step records something, so the name comes first
        return k.state(
            "Your name is not entered yet",
            k.button("/", "Enter your name", True),
            more="It goes with every decision you make.",
            you=True,
        )
    step = st.next_step
    if page.notice and step in (S.AI, S.CLAIMS, S.AUDIT):
        return ""  # a job works on that step now: the notice above says how far it is, and links it
    href, more = S.HREF[step], ""
    if step == S.FILES:
        some = any(r.ok for r in st.ready if r.step == "files")
        words = "This case needs one more file" if some else "This case has no files yet"
        act = "Add the files"
    elif step == S.AI:
        words, act = "The AI has nowhere to run yet", "Choose where the AI runs"
    elif step == S.CLAIMS:
        words, act = "The document is not split into claims yet", "Go to Claims"
        if st.undecided:
            words, act = st.undecided_wait, "Check the claims"
        elif st.cleared:
            words = "This case has no claims left"
    elif step == S.PHONES:
        words, act = "A phone has no named user yet", "Say who used each phone"
    elif step == S.AUDIT and st.zones:
        words, href, act = st.zones_wait, S.ZONES, zone_question.go(st.zones)
    elif step == S.AUDIT:
        words, act = _audit_words(st), "Go to Run the audit"
    elif step == S.RERUN:
        words, act = "The verdicts are out of date", "Re-run verdicts, on Claims"
        if st.decided:
            more = f"You made {k.listed(st.decided)} after the last update."
    elif step == S.REVIEW and st.next_claim is not None:
        waits = len(st.waiting)
        words = f"{k.count(waits, 'claim')} {'needs' if waits == 1 else 'need'} you"
        href, act = S.claim_href(st.next_claim), "Review the next claim"
    elif step == S.CONFIRM and st.next_claim is not None:
        left = len(st.to_confirm)
        words = (
            f"{left} of {k.count(len(st.judged), 'verdict')} {_waits(left)} for you to confirm "
            f"{'it' if left == 1 else 'them'}"
        )
        href, act = f"{S.claim_href(st.next_claim)}#verdict", "Confirm the next verdict"
    else:
        words, act = "Every verdict is confirmed", "Go to the report"
    # the report waits for nobody: it can always be saved again
    return k.state(words, k.button(href, act, True), more=more, you=step != S.SAVE)


def _audit_words(st: S.Standing) -> str:
    """How the audit stands when it is the next step."""
    if st.run is None:
        return "Everything is ready for the audit"
    if st.partial:
        done = f"{len(st.judged)} of {k.count(len(st.states), 'claim')}"
        return f"The audit has finished {done}"
    new = len(st.states) - len(st.judged)
    if new:
        return f"{k.count(new, 'claim')} {'has' if new == 1 else 'have'} no verdict yet"
    return "The verdicts need a new audit"


def _waits(n: int) -> str:
    return "waits" if n == 1 else "wait"


# what the way back calls a page of the case: the menu's name, or this one where the menu has none
# ("/" is Case in the menu, and what someone goes back to is the case)
_CALLED = {
    "/": "the case",
    "/run": "Audit progress",
    "/claim/new": "Add a claim",
    "/evidence": "the record",
    "/exhibit": "the exhibit",
    "/exhibit/match": "the message",
    "/selection/context": "the conversation",
}
_NO_CASE = {"/cases": "Cases", "/account": "Settings"}  # open with or without a case
# the parts of an address that say which record, claim or list it showed
_ASKED = ("id", "item", "from", "claim", "claims", "open", "q", "all", "views")


def way_back(referer: str | None, hosts: set[str], here: Here | None) -> str:
    """The link back to the page Help was opened from, by its name; "" when the browser names
    none, or one that is not this screen's own. Only a page on the lists above is linked, and its
    address is written anew, so nothing a request says sends the examiner anywhere else."""
    try:
        came = urlsplit(referer or "")
    except ValueError:  # not an address
        return ""
    if came.scheme != "http" or came.netloc not in hosts:
        return ""
    asked = {name: value for name, value in parse_qsl(came.query) if name in _ASKED}
    known: Mapping[str, str] = _NO_CASE
    if here is not None:
        known = {href: name for group in TAB_GROUPS for href, name in group} | _CALLED | _NO_CASE
    name = known.get(came.path)
    if came.path == "/claim" and here is not None:
        name = next((x.name for x in here.st.states if x.claim.id == asked.get("id")), None)
    return k.back(link(came.path, **asked), f"Back to {e(name)}") if name else ""


# ---------------------------------------------------------------- the questions


@dataclass(frozen=True)
class Question:
    key: str  # its address on Help: #q-update
    ask: str
    answer: str  # HTML
    links: tuple[tuple[str, str], ...] = ()  # (address, words): where to go on
    also: str = ""  # other words people use for it, for Find; not shown


def _question(x: Question, open: bool = False) -> str:
    go = "".join(f"<a href='{e(href)}'>{e(words)}</a>" for href, words in x.links)
    return k.fold(
        e(x.ask),
        x.answer + (f"<p class='hlp-go'>{go}</p>" if go else ""),
        open=open,
        id=f"q-{x.key}",
    )


def _say(*each: str) -> str:
    return "".join(f"<p>{x}</p>" for x in each)


def _pairs(rows: Iterable[tuple[str, str]]) -> str:
    each = "".join(f"<dt>{name}</dt><dd>{what}</dd>" for name, what in rows)
    return f"<dl class='hlp-pairs'>{each}</dl>"


def _first(states: Iterable[ClaimState]) -> ClaimState | None:
    """The one that comes first in the document."""
    return min(states, key=lambda x: claim_sort_key(x.claim.id), default=None)


def _by_check(x: ClaimState) -> bool:
    """Contradicted by Mabillon's code checks alone: no AI label, and nothing decided by anyone."""
    d = x.decision
    return (
        d is not None
        and grounds(x) == GROUNDS[:1]
        and not d.cited_evidence_ids
        and not x.expert_decided
    )


def _box_shows(st: S.Standing) -> bool:
    """Whether Claims shows the box with Re-run verdicts now (ui/pages.py run_banner)."""
    return bool(st.decided) and not st.rebuild and not st.partial and not st.busy


def _tested() -> str:
    """The export formats Mabillon was tested with (core/ingest/tested.py), in words."""
    named = []
    for importer, version in sorted(tested.TESTED):
        name, stated = tested.format_name(importer)
        named.append(f"{name}, {stated} {version}")
    many = "one is" if len(named) == 1 else f"{len(named)} are"
    return e(f"{many} tested: {'; '.join(named)}")


def _sent(n: int) -> str:
    """What this case sent to the cloud, counted in its own audit log."""
    if not n:
        return "Nothing from this case: its audit log holds no request to the cloud."
    each = "" if n == 1 else "each "
    return f"This case's audit log holds {k.count(n, 'request')} to the cloud, {each}word for word."


def _questions(here: Here | None) -> tuple[tuple[str, tuple[Question, ...]], ...]:
    """The questions, in their groups. A link into the case stands only where there is something
    to open: a claim that shows what the answer says, or a group that Claims lists."""
    st = here.st if here is not None else None
    states = st.states if st is not None else ()
    groups = {_verdict_group(x) for x in states}
    untested = _first(x for x in states if x.untested)
    by_check = _first(x for x in states if _by_check(x))

    def go(*each: tuple[str, str] | None) -> tuple[tuple[str, str], ...]:
        """The links that open now: none into a case when none is open."""
        return tuple(x for x in each if x is not None) if st is not None else ()

    return (
        (
            "Reviewing records and verdicts",
            (
                Question(
                    "ai",
                    "Does the AI decide the verdicts?",
                    _say(
                        "No. The AI proposes claims from the document and labels what each record "
                        "says about a claim. Fixed rules then set the verdict from the phone "
                        "records, Mabillon's code checks and your decisions.",
                        "A label nobody accepted never makes a claim Supported or Contradicted. "
                        "You confirm each verdict, or set your own.",
                    ),
                    (("/help#g-verdicts", "What each verdict means"),),
                ),
                Question(
                    "unproven",
                    "Why does a claim say Unproven?",
                    _say(
                        "The records reviewed so far do not settle it either way. That does not "
                        "mean the claim is false, and a record that was not found does not mean it "
                        "did not happen.",
                        "The claim lists what has to be true and shows which part is not "
                        "established. Often the next step is yours: a record waits for your "
                        "decision.",
                        "<b>Unproven, not tested</b> means no check Mabillon could set up settles "
                        "the claim. The claim's page says why. Check that claim yourself.",
                    ),
                    go(
                        ("/claims#unp", "See the Unproven claims") if "unp" in groups else None,
                        (S.claim_href(untested), f"One not tested: {untested.name}")
                        if untested is not None
                        else None,
                    ),
                ),
                Question(
                    "contradicted",
                    "Why is a claim Contradicted before I decided anything?",
                    _say(
                        "A check in Mabillon's code found phone records that do not fit the claim. "
                        "For example, the message has another time or another sender, or there is "
                        "contact on days the claim says there was none.",
                        "No AI label is used for this, and the claim lists the records the check "
                        "rests on. If you disagree, set your own verdict and say why.",
                    ),
                    go(
                        ("/claims#con", "See the Contradicted claims") if "con" in groups else None,
                        (S.claim_href(by_check), f"An example: {by_check.name}")
                        if by_check is not None
                        else None,
                    ),
                ),
                Question(
                    "update",
                    "I accepted a record. Why did the verdict not change?",
                    _say(
                        "Your decision is saved. It counts from the next full audit, because "
                        "something else the audit reads has changed since the last one."
                        if st is not None and st.rebuild
                        else "Your decision is saved. It counts once you press <b>Re-run "
                        "verdicts</b>, in the box at the top of Claims or of the claim. That "
                        "applies the fixed rules to your decisions and runs no AI.",
                        "Still Unproven after that? Usually another part of the claim is not "
                        "established yet, or a record that raises doubt still waits for you.",
                    ),
                    go(
                        (
                            "/claims",
                            "Re-run verdicts, on Claims"
                            if st is not None and _box_shows(st)
                            else "Open Claims",
                        )
                    ),
                ),
                Question(
                    "all",
                    "Do I have to decide every record?",
                    _say(
                        "No. Decide the records on the claims that need you. Records the model "
                        "labeled irrelevant wait for nobody, and once a claim is Supported, its "
                        "other supporting records are optional.",
                        "The report says which records nobody reviewed.",
                    ),
                    go(
                        ("/claims#you", "See the claims that need you")
                        if st is not None and st.to_review
                        else None
                    ),
                ),
                Question(
                    "confirm",
                    "What is the difference between accept and confirm?",
                    _pairs(
                        (
                            (
                                "Accept",
                                "You agree with the label on one record, such as that it supports "
                                "a part of the claim.",
                            ),
                            (
                                "Confirm contradiction",
                                "You agree that one record contradicts a part of the claim. The "
                                "verdicts are re-run at once, unless something changed that needs "
                                "a full audit.",
                            ),
                            (
                                "Confirm this verdict",
                                "You sign off on the claim as a whole. The report prints your name "
                                "with the verdict.",
                            ),
                        )
                    ),
                ),
                Question(
                    "change",
                    "Can I change a decision?",
                    _say(
                        "Yes. On the claim, under <b>Already decided</b>, open the record's "
                        "<b>Reason and details</b> and decide again. The new choice counts once "
                        "the verdicts are re-run or a full audit has run, and the audit log keeps "
                        "both.",
                        "If that changes a verdict you had confirmed, confirm it again.",
                    ),
                    go(("/log", "See every decision in the Audit log")),
                    also="undo",
                ),
                Question(
                    "disagree",
                    "What if I disagree with a verdict?",
                    _say(
                        "On the claim, open <b>Confirm or override the verdict</b>, choose your "
                        "own verdict and say why. The report prints it as an expert override, "
                        "with your reason.",
                        "To set Supported, first accept at least one record that supports the "
                        "claim.",
                    ),
                ),
                Question(
                    "missed",
                    "What if Mabillon missed a record I know about?",
                    _say(
                        "On the claim, open <b>Flag this verdict, or a record Mabillon missed</b> "
                        "and say where the record is. A flag is your note: it changes no verdict "
                        "and sends nothing.",
                        "If the record changes the answer, set your own verdict and name the "
                        "record in your reason. One limit: you can set Supported only after you "
                        "accept a supporting record that Mabillon did find.",
                    ),
                ),
            ),
        ),
        (
            "Files and phones",
            (
                Question(
                    "untested",
                    "Why does a file say “untested export format”?",
                    _say(
                        "Mabillon has not been tested with that format or version. "
                        f"So far {_tested()}.",
                        "Mabillon still reads the file, and the notice changes no verdict. Check "
                        "the results against the source tool, such as Cellebrite or AXIOM.",
                    ),
                    go((S.HREF[S.FILES], "See this case's files")),
                ),
                Question(
                    "curated",
                    "What is a curated report, and why can it not show absence?",
                    _say(
                        "Whoever made it chose which records went in. A message missing from it "
                        "may still be on the phone. So a curated report can show that a message "
                        "was sent, never that none was.",
                        "Mabillon treats every Cellebrite Excel or PDF report and every AXIOM "
                        "report as curated. Only a full extraction whose records cover the dates "
                        "can back a claim that nothing was sent.",
                    ),
                    go(
                        ("/request-letter", "Draft a letter asking for the full extractions"),
                        ("/gaps", "See the gaps in the records"),
                    ),
                ),
                Question(
                    "owner",
                    "What does saying who used a phone change?",
                    _say(
                        "Mabillon then reads the phone's own accounts as that person's. It takes "
                        "your word: a stipulation, not a finding. Every report lists it as a "
                        "limitation.",
                        "Whose phone it is does not say who used it. A claim that names that "
                        "person cannot become Supported until you or counsel accept a supporting "
                        "record.",
                    ),
                    go(
                        (S.HREF[S.PHONES], "See who used each phone"),
                        ("/identities", "People and accounts"),
                    ),
                ),
            ),
        ),
        (
            "The app and your case",
            (
                Question(
                    "close",
                    "Can I close Mabillon while the audit runs?",
                    _say(
                        "Closing it stops the audit. The claims it finished are kept. To go on "
                        "with the rest, press <b>Resume the audit</b> on Set up and run.",
                        "You don't have to wait for the end: review the finished claims while it "
                        "runs.",
                    ),
                    go(
                        ("/run", "See the audit's progress")
                        if st is not None and (st.busy or st.run is not None)
                        else None
                    ),
                    also="quit stop pause",
                ),
                Question(
                    "cloud",
                    "What was sent to the cloud?",
                    (_say(_sent(here.sent)) if here is not None else "")
                    + _say(
                        "A case uses the cloud (Claude, by Anthropic) only after you choose it on "
                        "Set up and run and state that its protective order and your client allow "
                        "it. Set up and run says what is sent and what Anthropic keeps. Each "
                        "request is written to the audit log before it is sent."
                    ),
                    go(
                        (S.HREF[S.AI], "Where the AI runs, on Set up and run"),
                        ("/log", "Open the Audit log"),
                    ),
                    also="internet online upload privacy",
                ),
                Question(
                    "passphrase",
                    "What if I lose the passphrase?",
                    _say(
                        "On Cases, type the recovery key in the same box. Then set a new "
                        "passphrase on Set up and run.",
                        "If both are lost, nobody can open the case, Mabillon included. Your "
                        "original evidence files are not touched.",
                    ),
                    (("/cases", "Open Cases"),),
                    also="password forgot forgotten",
                ),
                Question(
                    "keep",
                    "How do I hand over the report, or back up the case?",
                    _say(
                        "Report saves one file that opens in any browser, to print or send. It is "
                        "never encrypted, so send it with care.",
                        "<b>Back up this case</b>, on Set up and run, copies the whole case to a "
                        "new folder. The copy is encrypted only if the case is.",
                    ),
                    go(("/report", "Open Report"), ("/setup", "Open Set up and run")),
                    also="export pdf",
                ),
                Question(
                    "name",
                    "Where do I change my name, or save the AI key?",
                    _say("In Settings. Open Cases, then press Settings."),
                    (("/account", "Open Settings"),),
                ),
                Question(
                    "pages",
                    "What is each page under More for?",
                    _pairs(
                        (
                            f"<a href='{href}'>{e(name)}</a>" if st is not None else e(name),
                            e(MORE[href]),
                        )
                        for group in TAB_GROUPS
                        for href, name in group
                        if href not in PRIMARY_TABS
                    ),
                ),
            ),
        ),
    )


# what each page under More is for: the ones the bar does not already show by name
MORE = {
    "/": "Where this case stands, step by step",
    "/request-letter": "A draft asking for the full extractions",
    "/identities": "People and accounts: who used each account and number",
    "/exhibits": "The messages an exhibit shows, found in the phones",
    "/selection": "Quoted messages: what the document quotes, and what was sent around each quote",
    "/timeline": "Each date the document states, next to the phone records",
    "/gaps": "Gaps in the records: long stretches with no messages or calls",
    "/log": "Every step taken in this case",
    "/activity": "Examiner activity: which claims you opened, and for how long",
    "/cases": "The cases on this computer: open another one, or make a new one",
}


# ---------------------------------------------------------------- the nine steps


_STEP = {
    S.FILES: "The government's document as a PDF, and a report for each phone.",
    S.AI: "On this computer, or in the cloud if the case allows it.",
    S.CLAIMS: "The AI proposes claims from the document. Accept, reword or remove each one.",
    S.PHONES: "Your statement. Mabillon takes it as given.",
    S.AUDIT: "Mabillon looks up the records behind each claim, and fixed rules set its verdict.",
    S.REVIEW: "Accept or dismiss each record Mabillon found, with a short reason.",
    S.RERUN: "Your decisions count from here on. No AI runs.",
    S.CONFIRM: "Sign off on each claim, or set your own verdict.",
    S.SAVE: "One file to read, print or send.",
}


def _steps(here: Here | None) -> str:
    """The nine steps, what each one is, and where the open case is in them. A step that needs the
    audit first is not a link before it: its page would be empty."""
    st = here.st if here is not None else None
    rows = []
    for n, name in S.STEPS.items():
        now = st is not None and n == st.next_step
        done = st is not None and not now and st.done(n)
        opens = st is not None and (n <= S.AUDIT or st.run is not None)
        title = f"<a href='{e(S.HREF[n])}'>{e(name)}</a>" if opens else e(name)
        rows.append(
            f"<li{" aria-current='step'" if now else ''}>"
            f"{k.mark(n, 'now' if now else 'done' if done else '')}"
            f"<div><b>{title}</b><p>{e(_STEP[n])}</p></div></li>"
        )
    return f"<ol class='hlp-steps'>{''.join(rows)}</ol>"


# ---------------------------------------------------------------- the words


def _word(w: W.Word, group: str = "") -> str:
    """One word and its meaning. A verdict carries the mark it has on Claims. group: the name of
    its group, where words of several groups stand together."""
    name, cls = e(w.name), ""
    if w.like is not None:
        name = (
            f"<span class='verdict {_vcls(w.like)}'>{icon(_verdict_icon(w.like))}"
            f"<span class='w'>{name}</span></span>"
        )
        cls = " class=k-plain"
    under = f"<small>{e(group)}</small>" if group else ""
    return f"<div id='{e(w.key)}'><dt{cls}>{name}{under}</dt><dd>{e(w.means)}</dd></div>"


def _word_list(rows: Iterable[str], bare: bool = False) -> str:
    """bare: nothing stands above the first word, so no line is drawn there."""
    return f"<dl class='hlp-words{' hlp-bare' if bare else ''}'>{''.join(rows)}</dl>"


def _group_words(g: W.Group, alone: bool = False) -> str:
    """A group's words, under what they have in common. alone: in a card with no title inside."""
    line = f"<p class='hlp-in'>{e(g.line)}</p>" if g.line else ""
    return line + _word_list((_word(w) for w in g.words), bare=alone and not line)


def _group_names(g: W.Group) -> str:
    """A group's title with the words in it, so a word is found without opening the fold."""
    return (
        f"<span class='hlp-g'><b>{e(g.title)}</b>"
        f"<small>{e(', '.join(w.name for w in g.words))}</small></span>"
    )


# ---------------------------------------------------------------- Find


# the words of a question that say nothing about what is looked for
_SMALL = frozenset(
    "a an and are can did do does for from have how i in is it me my of on or so that the this to "
    "was what when where which who why with you your".split()
)


def _looked_for(typed: str) -> tuple[str, ...]:
    """The words to look for: each one typed, in any case and without the punctuation around it.
    The small words of a sentence are left out, unless nothing else was typed."""
    each = [w.strip("?.,;:\"'“”‘’()") for w in typed.casefold().split()]
    each = [w for w in each if w]
    return tuple([w for w in each if w not in _SMALL] or each)


def _ranked[T](look: tuple[str, ...], each: Iterable[tuple[T, str, str]]) -> list[T]:
    """Of (thing, its name, its text), the things whose name and text hold every word looked for:
    first those whose name alone does, then the rest, both in the order given."""
    named, other = [], []
    for thing, name, text in each:
        head, whole = name.casefold(), f"{name} {text}".casefold()
        if look and all(w in head for w in look):
            named.append(thing)
        elif look and all(w in whole for w in look):
            other.append(thing)
    return named + other


def _plain(answer: str) -> str:
    """An answer's words without its markup, for Find."""
    return html.unescape(re.sub(r"<[^>]*>", " ", answer))


# ---------------------------------------------------------------- report a problem


def _problem(
    report_text: str | None, withheld: str | None, case_open: bool, here: Here | None
) -> str:
    """How to reach the team: the three steps, the bug report's whole text, what it holds and what
    it leaves out, and a pilot's flags as counts."""
    placeholder = (
        " <span class='muted'>(placeholder: the Mabillon team sets the real address before any "
        "pilot)</span>"
        if SUPPORT_IS_PLACEHOLDER
        else ""
    )
    address = (
        f"<a class='hlp-addr' href='mailto:{e(SUPPORT_EMAIL)}'>{e(SUPPORT_EMAIL)}</a>{placeholder}"
    )
    say = "<p>Say what you did, what you saw and what you expected.</p>"
    never = (
        "<b>Never send case content</b>: no case files, no case database, no screenshots of "
        "evidence, no claim or message text."
    )
    if report_text is None:
        line = "Mabillon sends nothing itself."
        body = (
            k.note(
                "<p>The bug report was withheld: "
                f"{e(withheld or 'it could not be made')}. Nothing was saved. Tell support that "
                "the bug report was withheld, without sending case content.</p>",
                "err",
            )
            + k.note(f"<p>{never}</p>", mark="warn")
            + f"<div id='support'><p>Email {address}.</p>{say}</div>"
        )
    else:
        line = "Three steps. Mabillon sends nothing itself."
        scope = (
            "It describes this Mabillon install and the case open now (counts and states only)."
            if case_open
            else "No case is open, so it describes this Mabillon install only."
        )
        left_out = "".join(f"<li>{e(x)}</li>" for x in bug_report.WITHHELD)
        body = (
            k.note(f"<p>{never} Attach the bug report below instead.</p>", mark="warn")
            + "<div class='hlp-two'><ol class='hlp-do'>"
            "<li><div><a class='button' href='/help/bug-report.json' download>"
            f"{icon('save')}Save the bug report</a><p>After an error, save it before you close "
            "Mabillon: it remembers the error only while it is open.</p></div></li>"
            # the text this step points to stands right under it
            "<li><div><p>Read it. It is the text below.</p><details><summary>Exactly what the "
            "file holds</summary><pre class='hlp-file' tabindex='0' role='region' "
            f"aria-label='The bug report'>{e(report_text)}</pre></details></div></li>"
            f"<li id='support'><div><p>Attach it to an email to {address}.</p>{say}</div></li>"
            "</ol><div><h3>What the bug report holds</h3>"
            "<p>Versions, this computer's system and model setup, the last background job and "
            f"recent errors, with no case data. {e(scope)} You send it yourself.</p>"
            f"<h3>Left out on purpose</h3><ul>{left_out}</ul></div></div>"
        )
    return (
        "<section class='hlp-sec' id='bug-report'>"
        + k.group("Report a problem", line=line)
        + f"<div class='k-card'>{body}{_flags(here) if here is not None else ''}</div></section>"
    )


def _flags(here: Here) -> str:
    """The case's flags as counts, to save and share with the team in a pilot. What a flag is, and
    what the download holds: core/review/flags.py."""
    kinds = ", ".join(f"{F.KINDS[kind].lower()} {n}" for kind, n in here.flags)
    flags = k.count(sum(n for _, n in here.flags), "flag")
    return (
        "<details id='flags'><summary>In a pilot? Share your flags as counts</summary>"
        "<p>A flag is your note that a label or verdict looks wrong. Flags never change a "
        "verdict. The summary below is a download of counts only, for you to share with the "
        f"Mabillon team if you choose. This case has {flags}{f': {e(kinds)}' if kinds else ''}.</p>"
        "<form method='get' action='/flags/summary.json' class='hlp-pilot'>"
        "<label>Pilot name, if you are in a pilot (optional)"
        "<input type='text' name='pilot' maxlength='60'></label>"
        "<button type='submit'>Download the redacted summary</button></form>"
        "<p class='muted'>Counts, labels and versions only: no case text, names or ids. Nothing is "
        "sent.</p></details>"
    )


# ---------------------------------------------------------------- about Mabillon


DOES = (
    "Reads the government's document and the phone reports you already have (Cellebrite, Magnet "
    "AXIOM, iLEAPP and ALEAPP exports; none of these readers is checked on a real case's exports "
    "yet), and splits the document into claims.",
    "Checks each claim against the extraction and shows the records it rests on, so you do "
    "the reading of the evidence, not the scrolling.",
    "Marks each claim supported, contradicted or unproven from fixed, versioned rules. "
    "A claim is supported only when you or counsel accept its evidence, or, for a message, "
    "timing or count claim, when every part it needs passed Mabillon's code checks.",
    "Runs on this computer. Cloud AI is used only when your case allows it and you opt in.",
)
DOES_NOT = (
    "Decide anything for you, or give an opinion. Any opinion is yours.",
    "Extract phones, recover data, or replace Cellebrite, AXIOM or your own review.",
    "Treat “not found” as “did not happen”. Each search says what it covered.",
    "Publish any speed or accuracy figure. It has been tested on synthetic cases only.",
)


def _about() -> str:
    def listed(each: tuple[str, ...]) -> str:
        return f"<ul>{''.join(f'<li>{e(x)}</li>' for x in each)}</ul>"

    version = k.facts(
        (
            ("Mabillon", e(build.label(build.build_info()))),
            ("Verdict rules", e(RULE_VERSION)),
            ("Report", e(REPORT_VERSION)),
        )
    )
    return (
        "<section class='hlp-sec' id='about'>"
        + k.group(
            "What Mabillon does and does not do",
            line="Mabillon is a verification layer on top of Cellebrite and AXIOM. It checks what "
            "the government's document says about a phone against the phone's own records.",
        )
        + f"<div class='hlp-two'><div><h3>It does</h3>{listed(DOES)}</div>"
        f"<div><h3>It does not</h3>{listed(DOES_NOT)}<h3>This version</h3>{version}</div></div>"
        "</section>"
    )
