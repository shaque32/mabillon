"""Case overview (/): where the case stands, from the files to the saved report.

What to do next with its one button, what the audit says so far, the nine steps and how each
stands, what the other checks found, and the record of runs, versions and files. Which step is
next comes from ui/standing.py, as on every page that names it.
"""

from __future__ import annotations

import sqlite3
from collections import OrderedDict

from core import encryption, pipeline
from core.casework.cloud import SENT
from core.casework.remove import NOT_CLEARED, to_wipe
from core.contracts import Stance, StipulationStatus
from core.enrich.local_time import parse_utc
from core.identity.links import load_persons, unplaced_names
from core.report.fmt import e, q, typed
from core.report.html import (
    COVERAGE,
    EXTRACTION,
    SOURCE_KIND,
    audit_log_summary,
    build_label,
    quote_check_label,
    sources,
)
from core.report.selection import totals
from core.report.timeline import compute
from core.restore import store
from core.review import activity, device_names
from core.review import flags as F
from core.review import withheld as W
from core.review.status import ClaimState, claim_names
from core.selection.audit import SelectionAudit, selection_audit
from core.timeline.gaps import Gap
from core.timeline.settings import Settings
from ui import exhibits_page, zone_question
from ui import parts as k
from ui import standing as S
from ui.icons import icon
from ui.pages import (
    BY_NAME,
    ZONE_QUESTION,
    Page,
    _support_mark,
    _vcls,
    _verdict_group,
    _verdict_icon,
    format_notices,
    goes_against,
    grounds,
    link,
    partial_banner,
)
from ui.quotes import no_time
from ui.records import UNREAD

PURPOSE = "Where this case stands, from the files to the saved report."
# the most messages and calls the other checks are counted for while the page waits: about half a
# second of work. A larger case says what each page checks, and that page does the counting.
COUNTED = 25_000

# what each verdict means, for a reader who has not met the words yet
CONTRADICTED = "The phone records contradict a key part of the claim."
UNPROVEN = "Not established either way. It does not mean the claim is false."
SUPPORTED = {
    "v-sup": "An expert accepted the records that support the claim.",
    "v-supcou": "A defense lawyer, not an expert, accepted records that support the claim.",
    "v-supchk": "Every key part passed Mabillon's code checks. Nobody has confirmed it.",
    "v-supai": "The AI reviewer accepted the records. No expert has.",
}
OVERRIDDEN = "An expert set this verdict, with a reason."
OVERRIDDEN_EACH = "An expert set these verdicts, each with a reason."


def overview(
    conn: sqlite3.Connection,
    page: Page,
    ready: tuple = (),
    cloud: object | None = None,
    timeline: Settings | None = None,
) -> str:
    """ready: the set-up lines (core/casework/cases.py readiness); cloud: where the case's AI runs
    (core/casework/cloud.py CloudChoice); timeline: the case's timeline settings."""
    st = S.standing(conn, ready, busy=page.busy)
    held = S.held(conn)
    summary = audit_log_summary(conn)
    out = [_head(conn, page, st, held)]
    if not summary["chain_ok"]:
        out.append(
            "<div class='flash err' role='alert'><strong>Audit log hash chain FAILED "
            "VERIFICATION.</strong> The log was changed outside Mabillon. "
            "<a href='/log'>Open the log</a>.</div>"
        )
    if to_wipe(conn):
        out.append(k.limit(e(NOT_CLEARED)))
    out += [k.limit(e(r.text)) for r in ready if r.held]
    out.append(f"<div class='ov-top'>{_next(page, st, held)}{_results(st)}</div>")
    # the question about each phone's time zone: near the top while a result waits for it, or the
    # first audit is still to come
    zones = zone_question.section(conn, page, "/", "the audit is done" if st.busy else "")
    early = bool(st.zones) or (st.run is None and bool(zone_question.unanswered(conn)))
    if early:
        out.append(zones)
    out.append(_withheld(st.states))
    out.append(_steps(conn, st, held, cloud, bool(page.cloud_used)))
    if held.reports:
        out.append(_beyond(conn, held, timeline or Settings()))
    if not early:
        out.append(zones)
    out.append(_record(conn, page, st.run, summary))
    unfinished = partial_banner(conn, st.run) if st.partial and st.run is not None else ""
    return page.wrap(
        "Case",
        f"<div class='pg-overview'>{''.join(out)}</div>",
        format_notices(conn) + unfinished,
    )


# ---------------------------------------------------------------- the head and the next step


def _head(conn: sqlite3.Connection, page: Page, st: S.Standing, held: S.Held) -> str:
    # the case name is the expert's own text, so it is cited, not Mabillon's words
    title = q(page.case_name) if page.case_name else "Case overview"
    words, more = _stands(st, held, S.audited_at(conn, st.run)[0])
    # while the audit runs nothing has to be done, and a report can always be saved again
    waits = st.next_step != S.SAVE and not st.busy
    return k.head(title, PURPOSE, k.state(words, more=more, you=waits))


def _stands(st: S.Standing, held: S.Held, at: str) -> tuple[str, str]:
    """How things stand in one line, and a quieter one after it. at: when the audit started, not
    when the rules last ran on it again."""
    n = len(st.states)
    audited = f"Audited {k.day(at)}." if st.run is not None else ""
    now = f"{audited} The verdicts are up to date."
    if st.next_step == S.FILES:
        return (
            "This case needs one more file"
            if held.documents or held.reports
            else "This case has no files yet"
        ), ""
    if st.next_step == S.AI:
        return "Choose where the AI runs", "The files are in."
    if st.next_step == S.CLAIMS:
        if st.undecided:
            return st.undecided_wait, audited
        if st.cleared:
            return "This case has no claims left", "Every one was removed."
        return "The document is not split into claims yet", "The files are in."
    if st.next_step == S.PHONES:
        return "Say who used each phone", f"{k.count(n, 'claim')} ready to audit."
    if st.next_step == S.AUDIT:
        if st.busy:
            return "The audit is running", ""
        if st.run is None:
            return "Everything is ready for the audit", f"{k.count(n, 'claim')} to check."
        if st.partial:
            return f"The audit has finished {len(st.judged)} of {k.count(n, 'claim')}", ""
        if st.zones:
            return st.zones_wait, audited
        new = n - len(st.judged)
        if new:
            return (
                f"{k.count(new, 'claim')} {'has' if new == 1 else 'have'} no verdict yet",
                audited,
            )
        return "The verdicts need a new audit", audited
    if st.next_step == S.RERUN:
        return "The verdicts are out of date", (
            f"{st.made} after the last update." if st.decided else audited
        )
    if st.next_step == S.REVIEW:
        waits = len(st.waiting)
        return f"{waits} of {k.count(n, 'claim')} {'needs' if waits == 1 else 'need'} you", now
    if st.next_step == S.CONFIRM:
        left = len(st.to_confirm)
        return (
            f"{left} of {k.count(len(st.judged), 'verdict')} {_wait(left)} for you to confirm "
            f"{'it' if left == 1 else 'them'}",
            f"{_decided(st)} The verdicts are up to date.",
        )
    return "Every verdict is confirmed", now


def _decided(st: S.Standing) -> str:
    """No claim waits for a decision on a record: whether every record has one."""
    if not st.settled_open:
        return "Every record is decided."
    return f"No claim waits for a decision. {st.settled_open}."


def _wait(n: int) -> str:
    return "waits" if n == 1 else "wait"


def _next(page: Page, st: S.Standing, held: S.Held) -> str:
    """The one thing to do now, with the page's one solid button."""
    if not page.expert:
        # every other step records something, so the name comes first
        return _card(
            "Before anything else",
            "Enter your name",
            "<p>Your name goes with every decision you make.</p>",
            page.form(
                "/expert",
                "<div class='row'><input type='text' name='name' required maxlength='60' "
                "placeholder='Your name' aria-label='Your name'> "
                "<button type='submit' class='primary'>Start reviewing</button></div>",
                "box nameform",
                "/",
            ),
        )
    step = st.next_step
    where = f"Next: step {step} of {len(S.STEPS)}"
    after = _after(step)
    if step == S.FILES:
        needs = []
        if not held.documents:
            needs.append(f"<li>{icon('doc')}<span>The government's document, as a PDF</span></li>")
        if not held.reports:
            needs.append(
                f"<li>{icon('phone')}<span>An extraction report for each phone, from Cellebrite, "
                "Magnet AXIOM, iLEAPP or ALEAPP</span></li>"
            )
        return _card(
            where,
            "Add the files",
            "<p>Mabillon checks what the document says against the phones' own records, so it "
            f"needs both.</p><ul class='k-ticks'>{''.join(needs)}</ul>"
            "<p>It works on copies. Your files are not changed.</p>",
            k.button(S.HREF[step], "Add the files", True),
            after=after,
        )
    if step == S.AI:
        return _card(
            where,
            "Choose where the AI runs",
            "<p>The AI proposes the claims and labels the records it is asked about. It never "
            "sets a verdict. It can run on this computer, or in the cloud when the case's "
            "protective order allows it.</p>",
            k.button(S.HREF[step], "Choose where the AI runs", True),
            after=after,
        )
    if step == S.CLAIMS:
        if st.run is not None:  # proposed after an audit, or every claim it read was removed
            after = f"After this: {'finish the audit' if st.partial else 'run the audit again'}."
        if st.cleared:
            return _card(
                where,
                "Put a claim back, or add one",
                "<p>Every claim was removed, so there is nothing to audit.</p>",
                k.button(S.HREF[step], "Go to Claims", True),
                after=after,
            )
        return _card(
            where,
            "Check the claims",
            "<p>Read each proposed claim beside its paragraph, then accept it, reword it or "
            "remove it. Mabillon audits only the claims you keep.</p>"
            if st.undecided
            else "<p>The AI splits the document into claims, one statement each, and you accept, "
            "reword or remove every one. You can also write them yourself.</p>",
            k.button(S.HREF[step], "Check the claims" if st.undecided else "Go to Claims", True),
            after=after,
        )
    if step == S.PHONES:
        return _card(
            where,
            "Say who used each phone",
            "<p>You say whose phone each one is. It is a stipulation you make, not a finding, "
            "and without it a check on who sent a message cannot settle.</p>",
            k.button(S.HREF[step], "Say who used each phone", True),
            after=after,
        )
    if step == S.AUDIT:
        return _card(where, *_audit(st), after=after)
    if step == S.RERUN:
        return _card(
            where,
            "Re-run the verdicts",
            "<p>The verdicts on screen do not hold your latest decisions yet. Fixed rules apply "
            "them in one press. No AI runs.</p>",
            page.form(
                "/redecide",
                "<button type='submit' class='primary'>Re-run verdicts</button>",
                "",
                "/",
                "audit",
            )
            + "<a href='/claims'>See the claims</a>",
            after=after,
        )
    n = len(st.states)
    see = f"<a href='/claims'>See {'the claim' if n == 1 else f'all {n:,} claims'}</a>"
    if step == S.REVIEW and st.next_claim is not None:
        return _card(
            where,
            "Review the records",
            "<p>Read each record Mabillon found for a claim, then accept it or dismiss it, with "
            "a one-sentence reason.</p>" + _claim(st.next_claim, S.ask(st.next_claim)),
            k.button(S.claim_href(st.next_claim), "Review the next claim", True) + see,
            after=after,
        )
    if step == S.CONFIRM and st.next_claim is not None:
        return _card(
            where,
            "Confirm each verdict",
            "<p>Read each verdict and what it rests on, then confirm it or set your own. The "
            "report prints your name and the time with it.</p>"
            + _claim(st.next_claim, _rests(st.next_claim)),
            k.button(f"{S.claim_href(st.next_claim)}#verdict", "Confirm the next verdict", True)
            + see,
            after=after,
        )
    return _card(
        where,
        "Save the report",
        "<p>One file for the lawyer: every claim, its verdict and the records behind it, with "
        "your name and the time you confirmed each one.</p>",
        k.button("/report", "Go to the report", True) + see,
    )


def _audit(st: S.Standing) -> tuple[str, str, str]:
    """Step 5's title, words and buttons: running, not finished, needed again, or the first."""
    if st.busy:
        return (
            "The audit is running",
            "<p>Mabillon looks up the phone records behind each claim. You can keep working on "
            "the claims it has finished.</p>",
            k.button("/run", "See its progress", True),
        )
    if st.partial:
        return (
            "Finish the audit",
            f"<p>It stopped after {len(st.judged)} of {k.count(len(st.states), 'claim')}. "
            "Nothing it finished is lost: it goes on from there.</p>",
            k.button(S.HREF[S.AUDIT], "Go to Run the audit", True)
            + "<a href='/run'>See what it finished</a>",
        )
    if st.run is None:
        return (
            "Run the audit",
            "<p>Mabillon looks up the phone records behind each claim, and fixed rules set each "
            "verdict. You then decide on what it found.</p>",
            k.button(S.HREF[S.AUDIT], "Go to Run the audit", True),
        )
    see = "<a href='/claims'>See the claims</a>"
    if st.zones:
        return (
            f"Answer about {zone_question.whose(st.zones)}",
            f"<p>{e(st.why_changed)} Answer below, and make any other change you need. Then run "
            "the audit again, once: an answer counts only in an audit.</p>",
            k.button(f"#{ZONE_QUESTION}", zone_question.go(st.zones), True) + see,
        )
    return (
        "Run the audit again",
        f"<p>{e(st.why_again)} Re-running the verdicts is not enough: only an audit looks up the "
        "records again. Make every such change first, then run it once.</p>",
        k.button(S.HREF[S.AUDIT], "Go to Run the audit", True) + see,
    )


_AFTER = {
    S.FILES: "choose where the AI runs, check the claims, run the audit",
    S.AI: "check the claims, say who used each phone, run the audit",
    S.CLAIMS: "say who used each phone, then run the audit",
    S.PHONES: "run the audit",
    S.AUDIT: "review the records, confirm each verdict, save the report",
    S.REVIEW: "re-run the verdicts, confirm each one, save the report",
    S.RERUN: "review what is left, confirm each verdict, save the report",
}


def _after(step: int) -> str:
    if step == S.CONFIRM:
        return (
            "After this: save the report. You can <a href='/report/read'>open it as it stands</a>."
        )
    return f"After this: {_AFTER[step]}." if step in _AFTER else ""


def _card(where: str, title: str, body: str, acts: str, after: str = "") -> str:
    return (
        "<section class='k-next' id='audit' aria-labelledby='next'>"
        f"<p class='step'>{where}</p><h2 id='next'>{title}</h2>{body}"
        f"<div class='k-acts'>{acts}</div>"
        + (f"<div class='ov-then'>{after}</div>" if after else "")
        + "</section>"
    )


def _claim(st: ClaimState, what: str) -> str:
    """The claim to open, in the document's own words, where it stands and what it needs."""
    return (
        f"<div class='ov-claim'><div class='k-doc'>{q(st.claim.text)}</div>"
        f"<div class='k-src'>{e(st.name)} is next: {e(st.where)} of the government's document."
        f"{f' {e(what)}.' if what else ''}</div></div>"
    )


def _rests(st: ClaimState) -> str:
    """The claim's verdict in words, a Contradicted one with what it rests on."""
    by = grounds(st)
    return f"{st.label}, by {k.listed(by)}" if by else st.label


# ---------------------------------------------------------------- the results so far


def _results(st: S.Standing) -> str:
    """Each verdict with its mark, what it means and how many. Supported has a row for each
    basis it can rest on, so none reads as another; a part of Unproven that still waits on the
    examiner is counted under it in its own words."""
    title = "Results so far" if st.run is not None else "Results"
    head = (
        f"<div class='ov-rh'><h2 id='results'>{title}</h2>"
        "<a href='/help#words'>What the words mean</a></div>"
    )
    by: dict[str, list[ClaimState]] = {}
    for x in st.states if st.run is not None else ():
        by.setdefault(_verdict_group(x), []).append(x)
    con = by.get("con", [])
    rows = [
        _tally("con", "x-ring", "Contradicted", _contradicted(con), con, st.run),
        _tally("unp", "ring", "Unproven", UNPROVEN, by.get("unp", []), st.run),
    ]
    kinds: dict[str, list[ClaimState]] = {}
    for x in by.get("sup", []):
        kinds.setdefault(x.label, []).append(x)
    for label, group in sorted(kinds.items(), key=lambda kv: list(SUPPORTED).index(kv[1][0].css)):
        overridden = group[0].decision is not None and group[0].decision.override_note is not None
        means = OVERRIDDEN if overridden else SUPPORTED[group[0].css]
        rows.append(_tally("sup", "check-ring", label, means, group, st.run))
    if not kinds:
        means = (
            "None yet: records found as support count only once you accept them."
            if st.run is not None
            else "An expert or counsel accepted the records behind it, or every part passed "
            "Mabillon's code checks."
        )
        rows.append(_tally("sup", "check-ring", "Supported", means, [], st.run))
    if by.get("not"):
        rows.append(
            _tally(
                "not",
                "ring",
                "Not audited",
                "No verdict yet: the audit has not reached it."
                if st.partial or st.busy
                else "Not in the last audit: no verdict yet.",
                by["not"],
                st.run,
            )  # fmt: skip
        )
    lead = (
        ""
        if st.run is not None
        else "<p>None yet. The audit gives each claim one of three verdicts, with the phone "
        "records behind it.</p>"
    )
    foot = ""
    if st.judged and st.to_confirm:
        done = len(st.judged) - len(st.to_confirm)
        foot = k.limit(
            f"These can still change: you have {_settled(st)} {done} of "
            f"{k.count(len(st.judged), 'verdict')} (step&nbsp;{S.CONFIRM})."
        )
    return (
        f"<section class='k-card' aria-labelledby='results'>{head}{lead}"
        f"<ul class='ov-tally'>{''.join(rows)}</ul>{foot}</section>"
    )


def _contradicted(con: list[ClaimState]) -> str:
    """What the Contradicted claims rest on, true of each one counted: the phone records, or every
    ground by name once one of them has to be. A verdict an expert set rests on that expert's
    reason alone."""
    ruled = [x for x in con if x.decision is None or x.decision.override_note is None]
    n = len(con) - len(ruled)
    if n and not ruled:
        return OVERRIDDEN if n == 1 else OVERRIDDEN_EACH
    named = any(words in BY_NAME for x in ruled for words in grounds(x))
    said = goes_against(ruled) if named else CONTRADICTED
    others = "verdict, with a reason" if n == 1 else f"{n:,} verdicts, each with a reason"
    return f"{said} An expert set the other {others}." if n else said


def _tally(
    group: str, mark: str, name: str, means: str, states: list[ClaimState], run: dict | None
) -> str:
    n = len(states)
    title = f"<a href='/claims#{group}'>{e(name)}</a>" if n else e(name)
    # what a claim's own label says beyond the verdict's name, a claim nothing could test last
    more: dict[str, list[ClaimState]] = {}
    for x in sorted(states, key=lambda x: x.untested):
        if x.label != name and group in ("con", "unp"):
            more.setdefault(x.label, []).append(x)
    of = "".join(
        f"<span class='c'><span class='verdict {_vcls(each[0])}'>{icon(_verdict_icon(each[0]))}"
        f"<span class='w'>{e(label)}</span></span> {len(each)}</span>"
        for label, each in more.items()
    )
    return (
        f"<li class='t-{group if n else 'none'}{_support_mark(states)}'>"
        f"<span class='m{' open' if mark == 'ring' else ''}'>{icon(mark)}</span>"
        f"<div><b>{title}</b><small>{e(means)}</small></div>"
        + (f"<span class='n'>{n}</span>" if run is not None else "")
        + (f"<div class='of k-plain'>{of}</div>" if of else "")
        + "</li>"
    )


def _withheld(states: tuple[ClaimState, ...]) -> str:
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
    waits = any(not w.acknowledged for _st, w in rows)
    return (
        "<div id='withheld'>"
        + k.note(
            f"<p><strong>{e(W.summary([w for _st, w in rows]))}</strong></p><ul>{items}</ul>",
            "you" if waits else "",
        )
        + "</div>"
    )


# ---------------------------------------------------------------- the nine steps


def _steps(
    conn: sqlite3.Connection, st: S.Standing, held: S.Held, cloud: object | None, used: bool
) -> str:
    """Every step, done or not, with what it holds now. A step that needs the audit first is not
    a link before it: its page would be empty."""
    said = {
        S.FILES: _files(held),
        S.AI: _ai(st, cloud, used),
        S.CLAIMS: _claims(st),
        S.PHONES: _phones(conn, st),
        S.AUDIT: _audited(conn, st),
        S.REVIEW: _review(st),
        S.RERUN: _rerun(st),
        S.CONFIRM: _confirm(st),
        S.SAVE: "<p>One file for the lawyer. You can open it as it stands.</p>"
        if st.run is not None
        else "<p>One file for the lawyer: every claim, its verdict and its records.</p>",
    }
    rows, done = [], 0
    for n, name in S.STEPS.items():
        now = n == st.next_step
        ok = st.done(n) and not now
        done += ok
        href = S.HREF[n] if n <= S.AUDIT or st.run is not None else ""
        if n == S.AUDIT and (st.run is not None or st.busy) and not (now and not st.busy):
            href = "/run"  # its claims, one by one
        rows.append(k.step(n, "now" if now else "done" if ok else "", name, said[n], href))
    count = f"{done} done" if done else None
    return k.group("The nine steps", count) + f"<ol class='k-steps'>{''.join(rows)}</ol>"


def _files(held: S.Held) -> str:
    if not held.documents and not held.reports:
        return "<p>None yet</p>"
    one = len(held.documents) == 1
    out = [
        f"<p>{'The government' if one else 'A government'}'s document: {q(title)}"
        f"{f', {k.count(pages, "page")} of text' if pages else ''}</p>"
        for title, pages in held.documents
    ] or ["<p>No government document yet</p>"]
    if held.reports:
        out.append(
            f"<p>{k.count(held.reports, 'phone report')}: {k.count(held.messages, 'message')} and "
            f"{k.count(held.calls, 'call')}</p>"
        )
    else:
        out.append("<p>No phone report yet</p>")
    if held.untested:
        some = "" if held.untested == held.reports else f" in {held.untested} of {held.reports}"
        out.append(
            k.limit(
                f"Untested export format{some}. Check results against the source tool.", "flask"
            )
        )
    limit = S.coverage_limit(held)
    if limit:
        out.append(
            k.limit(f"{e(limit)} <a href='/request-letter'>Ask for the full extractions</a>")
        )
    return "".join(out)


def _ai(st: S.Standing, cloud: object | None, used: bool) -> str:
    out = []
    line = next((r for r in st.ready if r.step == "model"), None)
    if line is not None and line.ok:
        model = getattr(getattr(cloud, "config", None), "model", "")
        out.append(
            f"In the cloud: Claude, by Anthropic{f' ({e(model)})' if model else ''}"
            if getattr(cloud, "use", False)
            else "From now on, on this computer"
            if used
            else "On this computer"
        )
    elif st.run is None:
        out.append("On this computer, or in the cloud when the protective order allows it.")
    elif line is not None and "Choose where the AI runs" not in line.text:
        out.append(e(line.text))  # chosen, but it cannot run: why, and what to do
    else:
        out.append("Not chosen yet. Needed only to propose claims or to run the audit again.")
    if used and not getattr(cloud, "use", False):
        out.append(SENT)
    if pipeline.scripted_demo(st.run):
        out.append("No AI ran in this demo: its labels are scripted.")
    return "".join(f"<p>{x}</p>" for x in out)


def _claims(st: S.Standing) -> str:
    n = len(st.states)
    if st.cleared:
        return "<p>No claim is left: every one was removed</p>"
    if not n:
        return (
            "<p>The AI splits the document into claims. You accept, reword or remove each one.</p>"
        )
    waits = st.undecided
    left = f"<p>{waits} still {_wait(waits)} for you to check</p>" if waits else ""
    return f"<p>{k.count(n, 'claim')} from the document</p>{left}"


def _phones(conn: sqlite3.Connection, st: S.Standing) -> str:
    """Who used each phone, as stipulated, with the document's own names for it, and the names
    in the claims that no person in the case carries yet."""
    devices = list(conn.execute("SELECT id, label FROM devices ORDER BY id"))
    stips = {s.subject_id: s for s in pipeline.load_stipulations(conn)}
    named = device_names.logged_names(conn)
    out = []
    for dev_id, label in devices:
        s = stips.get(dev_id)
        # the stipulation in words: the device's id is in its hover title, not the text
        who = (
            f"<span title='{e(dev_id)}'>Stipulated: "
            f"{q(s.statement.replace(f' ({dev_id})', ''))}</span>"
            if s is not None and s.status == StipulationStatus.CONFIRMED
            else f"Nobody named yet for {q(label)}"
        )
        names = named.get(dev_id, [])
        called = f" The document calls it {q(', '.join(names))}." if names else ""
        out.append(f"<p id='dev-{e(dev_id)}'>{who}{called}</p>")
    if not out:
        return "<p>You say whose phone each one is, as a stipulation, not a finding.</p>"
    left = unplaced_names(conn, load_persons(conn)) if st.run is not None else []
    if left:
        places = [
            f"{q(u.name)}, in {e(k.listed(claim_names(conn, u.claim_ids)))}" for u in left[:3]
        ]
        more = f" and {len(left) - 3} more" if len(left) > 3 else ""
        out.append(
            k.limit(
                f"{k.count(len(left), 'name')} to place: {'; '.join(places)}{more}. "
                "<a href='/identities'>Go to People and accounts</a>"
            )
        )
    return "".join(out)


def _audited(conn: sqlite3.Connection, st: S.Standing) -> str:
    if st.busy:
        return "<p>Running now</p>"
    if st.empty or st.run is None:
        return (
            "<p>Mabillon looks up the phone records behind each claim. Fixed rules set each "
            "verdict.</p>"
        )
    at = k.clock(S.audited_at(conn, st.run)[0])
    n, all_ = len(st.judged), len(st.states)
    which = f"All {k.count(n, 'claim')}" if n == all_ else f"{n} of {k.count(all_, 'claim')}"
    since = "<p>Something was added or changed after it</p>" if st.overtaken else ""
    waits = f"<p>{e(st.zones_wait)}</p>" if st.zones else ""
    return f"<p>{which} audited {e(at)}</p>{since}{waits}"


def _review(st: S.Standing) -> str:
    if st.empty:
        return "<p>You accept or dismiss each record it found, with a reason.</p>"
    if not st.to_review:
        said = (
            f"No claim waits. {st.settled_open}" if st.settled_open else "Every record is decided"
        )
        return f"<p>{said}</p>" if st.audited else "<p>None waits now</p>"
    if len(st.waiting) > len(st.to_review):  # a verdict to bring up to date needs them too
        return f"<p>{st.need}</p>"
    if len(st.to_review) > 3:
        n = st.decisions
        return f"<p>{k.count(n, 'decision')} to make, on {k.count(len(st.to_review), 'claim')}</p>"
    first = [x for x in st.to_review if S.open_items(x)]
    rest = [x for x in st.to_review if not S.open_items(x)]
    said = []
    if first:
        said.append(
            f"{e(k.listed(x.name for x in first))} {'has' if len(first) == 1 else 'have'} records "
            "to decide."
        )
    said += [f"{e(x.name)}: {e(S.ask(x)[:1].lower() + S.ask(x)[1:])}." for x in rest]
    return f"<p>{' '.join(said)}</p>"


def _rerun(st: S.Standing) -> str:
    if st.empty or st.run is None:
        return "<p>The rules run again with your decisions.</p>"
    if st.partial:
        return "<p>After the audit has finished</p>"
    if st.decided:
        return f"<p>Waiting: {e(k.listed(st.decided))}</p>"
    if st.overtaken:
        return "<p>After the new audit</p>"
    if st.stale:
        return "<p>Waiting</p>"
    if st.to_review:
        return "<p>Up to date. A new decision changes a verdict only after the next update.</p>"
    return f"<p>Up to date since {e(k.clock(str(st.run['started_at_utc'])))}</p>"


def _confirm(st: S.Standing) -> str:
    if st.empty:
        return "<p>The report prints your name and the time with it.</p>"
    n = len(st.judged)
    return f"<p>{n - len(st.to_confirm)} of {n} {_settled(st)}</p>"


def _settled(st: S.Standing) -> str:
    """What the examiner did with a verdict: "confirmed", or both words once one was set by
    them instead (an override)."""
    own = any(x.decision and x.decision.override_note is not None for x in st.judged)
    return "confirmed or set" if own else "confirmed"


# ---------------------------------------------------------------- the other checks


# (the case's records and settings, as a key) -> the four lines, so a page opened again does not
# count again. Small: one entry per case state, in memory only, dropped oldest first.
_COUNTED: OrderedDict[tuple, dict[str, str]] = OrderedDict()
encryption.on_lock(_COUNTED.clear)


def _beyond(conn: sqlite3.Connection, held: S.Held, s: Settings) -> str:
    """What Timeline, Quoted messages, Gaps and Exhibits found, each a row that opens its page."""
    said = _found(conn, held, s)
    rows = "".join(
        f"<li class='k-row ov-more'><b>{name}</b><span class='f'>{said[href]}</span>"
        f"<a class='cover' href='{href}' aria-label='Open {name}'>{icon('right')}</a></li>"
        for href, name in (
            ("/timeline", "Timeline"),
            ("/selection", "Quoted messages"),
            ("/gaps", "Gaps in the records"),
            ("/exhibits", "Exhibits"),
        )
    )
    return (
        k.group(
            "Beyond the claims",
            line="Other checks of the document and the phones. They change no verdict, and the "
            "report prints them.",
        )
        + f"<ul class='k-list'>{rows}</ul>"
    )


def _found(conn: sqlite3.Connection, held: S.Held, s: Settings) -> dict[str, str]:
    if held.messages + held.calls > COUNTED:
        return {
            "/timeline": "Each date and time the document states, next to the phone records.",
            "/selection": "What the document quotes, and the messages around each quote.",
            "/gaps": f"Stretches of {_hours(s.gap_hours)} or more with no records. Not found does "
            "not mean it did not happen.",
            "/exhibits": _exhibits(conn),
        }
    # everything the counts rest on is in the audit log, so its newest entry that is not a view
    # of a page names the state they were counted in
    newest = conn.execute(
        "SELECT hash FROM audit_log WHERE action != ? ORDER BY seq DESC LIMIT 1", (activity.VIEW,)
    ).fetchone()
    key = (newest[0] if newest else "", held, s)
    said = _COUNTED.get(key)
    if said is None:
        views = compute(conn, s)
        audit = selection_audit(conn)
        said = {
            "/timeline": _dates(views.rows),
            "/selection": _quoted(audit),
            # as the Gaps page leads with them: a gap inside one conversation stays on that page
            "/gaps": _gaps([g for g in views.gaps if g.series.scope != "thread"], held, s),
            "/exhibits": _exhibits(conn, counted=True),
        }
        if not held.documents:
            said["/timeline"] = "No government document yet, so there are no dates to compare."
            said["/selection"] = "No government document yet, so there are no quotes to place."
        _COUNTED[key] = said
        while len(_COUNTED) > 8:
            _COUNTED.popitem(last=False)
    return said


def _dates(rows: list) -> str:
    if not rows:
        return "The document states no date or time Mabillon can read."
    flagged = S.flagged_dates(r.status for r in rows)
    lead = f"The document states {k.count(len(rows), 'date or time', 'dates and times')}."
    return f"{lead} {k.listed(flagged) if flagged else 'The Timeline flags none'}."


def _quoted(audit: SelectionAudit) -> str:
    units = audit.of("document")
    if not units:
        return "The document quotes no message."
    if not any(u.passages for u in units):
        return "No quote in the document is tied to one message."
    passages = [p for u in units for p in u.passages]
    unknown = no_time(passages)
    if unknown and all(p.untimed for p in passages):
        return unknown
    after = f" {unknown}" if unknown else ""
    left = totals(units, audit.same).left_out
    if not left:
        return f"No message found around the document's quotes is left out.{after}"
    return (
        f"{k.count(left, 'message')} around the document's quotes {'is' if left == 1 else 'are'} "
        f"not quoted in it.{after}"
    )


def _hours(n: int) -> str:
    return k.count(n // 24, "day") if n % 24 == 0 else k.count(n, "hour")


def _gaps(listed: list[Gap], held: S.Held, s: Settings) -> str:
    n, long = len(listed), f"{_hours(s.gap_hours)} or more with no records"
    if not n:
        return f"No stretch of {long} is listed."
    # one can also be of a whole phone, or of its call log
    if all(g.series.scope == "app" and g.series.app != "Calls" for g in listed):
        long += " from an app"
    where = (
        f", in {k.count(held.reports, 'curated report')}"
        if held.curated == held.reports
        else f", in {k.count(held.reports, 'phone report')}"
    )
    return f"{n} listed: stretches of {long}{where}. Not found does not mean it did not happen."


def _exhibits(conn: sqlite3.Connection, counted: bool = False) -> str:
    """Up to two exhibits: how many of the messages each shows were found, and how many around
    them it leaves out, as Exhibits says it. counted: the case is small enough to count them."""
    each = store.load_exhibits(conn)
    if not each:
        return "None added yet. Paste an exhibit's messages to find them in the phones."
    if len(each) > 2 or not counted:
        return f"{len(each)} added. Open it for what each one shows and leaves out."
    shown = exhibits_page.counts(conn, [x.id for x in each])
    return " ".join(f"{q(x.label)}: {_shows(shown.get(x.id))}" for x in each)


def _shows(s: exhibits_page.Shown | None) -> str:
    if s is None:  # the count ran out of time: Exhibits goes on from there
        return "open it for what it shows and leaves out."
    if s.stale:
        return "search it again, because what was found may have changed."
    if not s.searched:
        return "not searched yet, because the case holds no phone messages."
    if not s.lines:
        return "only names and times are typed in, so there is no message to find."
    said = f"{s.found} of {k.count(s.lines, 'message')} found in the phones."
    if not s.left:
        return said
    around = "it" if s.found == 1 else "them"
    return (
        f"{said} {k.count(s.left, 'message')} around {around} {'is' if s.left == 1 else 'are'} "
        "not in the exhibit."
    )


# ---------------------------------------------------------------- for the record


def _record(conn: sqlite3.Connection, page: Page, run: dict | None, summary: dict) -> str:
    """When the audit ran, the rules, the audit log's state and the name decisions carry, in two
    lines; then the run, every version and the flags in a fold, and each file's hash in another."""
    entries = k.count(summary["entries"], "entry", "entries")
    chain = "intact" if summary["chain_ok"] else "<strong>FAILED VERIFICATION</strong>"
    log = f"<a href='/log'>Audit log</a> {chain}, {entries}."
    srcs = sources(conn)
    if run is None:
        none = "No file and no audit yet." if not srcs else "No audit yet."
        line = f"{log} {none}"
    else:
        line = f"{_ran(conn, run)} Rules {e(run['rule_version'])}. {log}"
    who = (
        f"Decisions you record carry the name {typed(page.expert)}. "
        "<a href='/account'>Change it in Settings</a>"
        if page.expert
        else ""
    )
    head = (
        "<div class='k-gh'><h2 id='record'>For the record</h2>"
        f"<p class='rec-line'>{line}</p>{f'<p>{who}</p>' if who else ''}</div>"
    )
    return head + k.folds(
        _versions(conn, run, summary) if run is not None else "", _hashes(conn, srcs)
    )


def _ran(conn: sqlite3.Connection, run: dict) -> str:
    first = S.audited_at(conn, run)[0]
    said = f"Audited {e(k.clock(first))} {_utc(first)}"
    if run.get("mode") == "rules_only":
        return f"{said}, verdicts updated {_later(first, str(run['started_at_utc']))}."
    if run.get("partial"):
        return f"{said}, not finished."
    return f"{said}, full audit."


def _utc(at: str) -> str:
    return f"<span class='ov-nb'>({e(k.utc(at))})</span>"


def _later(first: str, again: str) -> str:
    """When the rules last ran, next to the audit's own time: so many seconds or minutes later
    within an hour of it, else the time itself. The exact UTC time is in the fold below."""
    try:
        past = int((parse_utc(again) - parse_utc(first)).total_seconds())
    except UNREAD:
        past = -1
    if 0 <= past < 60:
        return f"{k.count(past, 'second')} later"
    if 0 <= past < 3600:
        return f"{k.count(past // 60, 'minute')} later"
    return f"{e(k.clock(again))} {_utc(again)}"


def _versions(conn: sqlite3.Connection, run: dict, summary: dict) -> str:
    how = (
        "the verdict rules run again after expert review, on the audit "
        f"<span class='mono'>{e(run['from_run'])}</span>"
        if run.get("mode") == "rules_only"
        else "audit not finished, labeling incomplete"
        if run.get("partial")
        else "full audit"
    )
    chain = "verified" if summary["chain_ok"] else "<strong>FAILED VERIFICATION</strong>"
    flags = len(F.active_flags(conn))
    return k.fold(
        "Audit, versions and flags",
        k.facts(
            [
                (
                    "Latest run",
                    f"<span class='mono'>{e(run['run_id'])}</span>, {how}. "
                    "<a href='/run'>Its claims, one by one</a>",
                ),
                ("Started (UTC)", e(run["started_at_utc"])),
                (
                    "Versions",
                    f"Mabillon {e(build_label(run))}, rule version {e(run['rule_version'])}, "
                    f"quote check {e(quote_check_label(run))}, contracts "
                    f"{e(run['contracts_version'])}",
                ),
                (
                    "Audit log",
                    f"<a href='/log'>{summary['entries']} entries</a>, hash chain {chain}",
                ),
                (
                    "Flags",
                    f"<a href='/help#flags'>{flags}</a> "
                    f"{'label or verdict' if flags == 1 else 'labels or verdicts'} marked as "
                    "wrong",
                ),
            ]
        ),
    )


def _hashes(conn: sqlite3.Connection, srcs: list[tuple]) -> str:
    """Each imported file with its SHA-256, one under the other, so a hash stays on one line."""
    if not srcs:
        return ""
    phones: dict[str, list[str]] = {}
    for sid, label in conn.execute("SELECT source_id, label FROM devices ORDER BY id"):
        phones.setdefault(sid, []).append(label)
    titles = dict(conn.execute("SELECT source_id, title FROM govdocs"))
    files = []
    for sid, kind, fidelity, extraction, name, sha, tool, version, at in srcs:
        # kind, coverage and extraction in the report's words, not the stored ids
        what = e(SOURCE_KIND.get(kind, kind))
        if sid in titles:
            what += f", {q(titles[sid])}"
        elif sid in phones:
            what += f" of {q(', '.join(phones[sid]))}"
        files.append(
            f"<div><h3>{q(name)}</h3>"
            + k.facts(
                [
                    ("Kind", what),
                    ("Coverage", e(COVERAGE.get(fidelity, fidelity))),
                    ("Extraction", e(EXTRACTION.get(extraction, extraction))),
                    ("SHA-256", f"<span class='mono'>{e(sha)}</span>"),
                    ("Made by", k.made_by(tool, version)),
                    ("Imported", f"{e(k.clock(at))} {_utc(at)}"),
                    ("File id", f"<span class='mono'>{e(sid)}</span>"),
                ]
            )
            + "</div>"
        )
    return k.fold(
        "Files and their SHA-256 hashes (chain of custody)",
        f"<div class='ov-files'>{''.join(files)}</div>",
        count=len(files),
    )
