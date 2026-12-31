"""Report (/report): the page in front of the report.

What still waits before the report goes out, what the report says now and what each verdict rests
on, the limits it prints, and where to read, save and print it. The report itself is a document
of its own (core/report/html.py): on screen at /report/read, and one file from
/report?download=1. This page only reads the case. Which step and which claim come next is
ui/standing.py's answer, as on every page that names them, and every count is the report's own.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from core import pipeline
from core.contracts import Stance
from core.ingest import coverage
from core.report.fmt import e, q, typed, value
from core.report.selection import totals
from core.report.timeline import compute
from core.review import activity, reworded
from core.review.status import ClaimState, _agent
from core.selection.audit import selection_audit
from core.timeline.settings import Settings
from ui import parts as k
from ui import standing as S
from ui import zone_question
from ui.icons import icon
from ui.overview_page import COUNTED
from ui.pages import (
    GROUNDS,
    Page,
    _earned,
    _vcls,
    _verdict_group,
    _verdict_icon,
    format_notices,
    grounds,
)

PURPOSE = "What you hand to the lawyer: each claim, its verdict, and the records behind it."
READ, DOWNLOAD = "/report/read", "/report?download=1"
LISTED = 5  # the claims a step lists; the rest are counted, with the way to them
SAVED_PLAIN = (
    "<b>The saved file is not encrypted, even when the case is.</b> It holds quoted messages, "
    "names and phone numbers."
)
REQUEST = "<a href='/request-letter'>Draft a request for the full extractions</a>"
# Log entries that leave the case and its report as they were, so a copy saved before one still
# shows the case as it stands.
UNCHANGED = (
    activity.VIEW,
    "bundle.export",
    "case.backup",
    "case.encrypt",
    "case.passphrase",
    "case.recovery_key",
    "case.wipe_removed",
)


# ---------------------------------------------------------------- the last copy


@dataclass(frozen=True)
class Copy:
    """The last report Mabillon made for saving."""

    at: datetime | str
    kept: bool  # its own window put it in the Downloads folder, since Mabillon started
    changed: bool  # the case changed after it


@dataclass(frozen=True)
class Save:
    """What the page can say about saving the report."""

    name: str  # the file's name, if it is saved now
    window: bool  # Mabillon's own window saves it; in a browser, the browser does
    last: Copy | None = None

    @property
    def current(self) -> bool:
        """The last copy is in the Downloads folder and still shows the case as it stands."""
        return self.last is not None and self.last.kept and not self.last.changed


def last_copy(
    conn: sqlite3.Connection, made: datetime | None = None, kept: bool = False
) -> Copy | None:
    """The newest report made for saving: the log keeps each one, as a page that was opened.

    The log cannot say whether a browser kept the file. made, kept: when Mabillon's own window
    was last given one for this case, and whether it could save it. One that it could not save is
    no copy, so the one before it is the last."""
    lost = pipeline.iso(made) if made is not None and not kept else None
    row = conn.execute(
        "SELECT seq, at_utc FROM audit_log WHERE action = ? AND (? IS NULL OR at_utc < ?)"
        " AND (json_extract(payload_json, '$.page') = '/report.html'"
        " OR (json_extract(payload_json, '$.page') = '/report'"
        " AND json_extract(payload_json, '$.query.download') = '1')) ORDER BY seq DESC LIMIT 1",
        (activity.VIEW, lost, lost),
    ).fetchone()
    if row is None:
        return None
    changed = conn.execute(
        "SELECT 1 FROM audit_log WHERE seq > ? AND action NOT IN (SELECT value FROM json_each(?))"
        " LIMIT 1",
        (row[0], json.dumps(UNCHANGED)),
    ).fetchone()
    return Copy(made if made is not None and kept else row[1], kept, changed is not None)


# ---------------------------------------------------------------- the page


def report_page(
    conn: sqlite3.Connection,
    page: Page,
    save: Save,
    ready: tuple = (),
    timeline: Settings | None = None,
    refused: str = "",
) -> str:
    """ready: the set-up lines (core/casework/cases.py readiness). refused: why Mabillon would not
    print the report that was just asked for."""
    st = S.standing(conn, ready, busy=page.busy)
    held = S.held(conn)
    out = [_refusal(refused) if refused else ""]
    if not st.judged:
        out += [k.head("Report", PURPOSE), _your_name(page), _nothing(page, st, held)]
        out.append(_early(conn, held, timeline or Settings()))
        out.append(_save_early(st, held, save))
        return _wrap(page, out, format_notices(conn))
    read = k.button(READ, "Read the report")
    out += [k.head("Report", PURPOSE, _stands(page, st), acts=read), _your_name(page)]
    if st.next_step == S.SAVE:
        out.append(f"<div class='k-aside rep-end'>{_last_step(page, save)}{_steps(st)}</div>")
    else:
        out.append(k.group("Still open", line=_as_it_stands(st, save)))
        out.append(f"<div class='k-aside'>{_steps(st)}{_save_card(st, save)}</div>")
    out.append(f"<div class='rep-two'>{_says(conn, page, st)}{_limits(conn, held)}</div>")
    out.append(_parts(conn, st))
    return _wrap(page, out, _out_of_date(page, st) if st.next_step == S.RERUN else "")


def _wrap(page: Page, out: list[str], notices: str) -> str:
    return page.wrap("Report", f"<div class='pg-report'>{''.join(out)}</div>", notices)


def _refusal(why: str) -> str:
    return k.note(
        "<p><b>No report was made, and nothing was saved.</b> A line of Mabillon's own in it uses "
        "a word Mabillon never prints. This is a fault in Mabillon, not in the case.</p>"
        "<p><a href='/help#bug-report'>Send a bug report</a></p>"
        f"<details><summary>What the check said</summary><p>Page withheld: {q(why)}</p></details>",
        "err",
    )


def _your_name(page: Page) -> str:
    """With no name yet, the name comes first: every step records something under it."""
    if page.expert:
        return ""
    return (
        "<section class='k-next rep-name' aria-labelledby='name'>"
        "<p class='step'>Before anything else</p><h2 id='name'>Enter your name</h2>"
        "<p>The report prints it as who prepared it, and beside each verdict you confirm. Without "
        "one it says &quot;examiner not named&quot;.</p>"
        + page.form(
            "/expert",
            "<div class='row'><input type='text' name='name' required maxlength='60' "
            "placeholder='Your name' aria-label='Your name'> "
            "<button type='submit' class='primary'>Continue</button></div>",
            "box nameform",
            "/report",
        )
        + "</section>"
    )


def _out_of_date(page: Page, st: S.Standing) -> str:
    """The verdicts miss a decision: the one press that applies it. No name yet: the name form's
    button leads, since the re-run would be refused."""
    lead = " class='primary'" if page.expert else ""
    return (
        f"<div class='banner'><strong>The verdicts are out of date.</strong> {_since(st)}. "
        "No AI runs."
        + page.form(
            "/redecide", f"<button type='submit'{lead}>Re-run verdicts</button>", "", "/report"
        )
        + "</div>"
    )


def _decided(st: S.Standing) -> list[str]:
    """What was decided after the last update: "2 decisions", as ui/pages.py decided_since counts
    them; nothing when it was a change that has no count."""
    return [x.replace("evidence decision", "decision") for x in st.decided]


def _since(st: S.Standing) -> str:
    said = e(k.were_made(_decided(st)))
    return (
        f"{said} after the last update"
        if said
        else "Something they rest on changed after the last update"
    )


def _stands(page: Page, st: S.Standing) -> str:
    """How things stand, with the one thing to do next beside it."""
    lead = bool(page.expert)  # without a name, the name form has the one solid button
    if st.busy:
        return k.state("The audit is running", k.button("/run", "See its progress", lead))
    if st.next_step == S.AUDIT:
        why = (
            f"the audit stopped after {len(st.judged)} of {k.count(len(st.states), 'claim')}"
            if st.partial
            else "the verdicts need a new audit"
        )
        go = k.button(S.HREF[S.AUDIT], "Go to Run the audit", lead)
        if st.zones:
            why = st.zones_wait[:1].lower() + st.zones_wait[1:]
            go = k.button(S.ZONES, zone_question.go(st.zones), lead)
        return k.state(f"Not finished: {why}", go, you=True)
    if st.next_step == S.CLAIMS:  # no audit can start before they are decided
        go = k.button(S.HREF[S.CLAIMS], "Check the claims", lead)
        return k.state(f"Not finished: {st.undecided_wait}", go, you=True)
    if st.next_step == S.SAVE:
        n = len(st.judged)
        said = f"{n} of {k.count(n, 'verdict')} {_settled(st.judged)}"
        return k.state(f"Nothing waits on you: {said}" if page.expert else said)
    if st.to_review:
        n = len(st.waiting)  # as Claims counts them, a verdict to re-run too
        go = k.button(S.claim_href(st.to_review[0]), "Review the next claim", lead)
        need = "needs" if n == 1 else "need"
        return k.state(f"Not finished: {k.count(n, 'claim')} {need} you", go, you=True)
    if st.next_step == S.RERUN or not st.to_confirm:  # the banner above holds the button
        return k.state("Not finished: the verdicts are out of date", you=True)
    go = k.button(f"{S.claim_href(st.to_confirm[0])}#verdict", "Confirm the next verdict", lead)
    left = k.count(len(st.to_confirm), "verdict")
    return k.state(f"Not finished: {left} to confirm", go, you=True)


def _settled(states: Iterable[ClaimState]) -> str:
    """What the examiner did with the verdicts: both words once one was set by an expert."""
    own = any(x.decision and x.decision.override_note is not None for x in states)
    return "confirmed or set" if own else "confirmed"


# ---------------------------------------------------------------- the steps before the last


def _as_it_stands(st: S.Standing, save: Save) -> str:
    """The line over the steps: which ones, and what a copy saved before they are done says."""
    again = st.next_step in (S.CLAIMS, S.AUDIT)
    left = f"{S.AUDIT if again else S.REVIEW} to {S.CONFIRM} of {len(S.STEPS)}"
    if st.next_step == S.CLAIMS:
        left = f"{S.CLAIMS} and {left}"
    now = "<a href='#save'>A copy saved now</a>"
    unread = len(st.states) - len(st.judged)
    if st.next_step == S.RERUN and st.decided:
        counted = all(x[0].isdigit() for x in st.decided)
        what = f"the {e(k.listed(_decided(st)))}" if counted else "what was decided since"
        one = not counted or (len(st.decided) == 1 and st.decided[0].startswith("1 "))
        said = f"{now} shows {what}, but its verdicts do not count {'it' if one else 'them'} yet."
    elif again and unread:
        said = f"{now} prints {k.count(unread, 'claim')} with no verdict."
    elif again or st.next_step == S.RERUN:
        said = f"{now} prints the verdicts as the last update left them."
    elif save.current:
        said = "The copy you saved prints each of these as it stands."
    else:
        said = f"{now} prints each of these as it stands."
    return f"Steps {left}. {said}"


def _steps(st: S.Standing) -> str:
    """The steps left before the report is saved, each with how it stands, and under the one to do
    (the first that is not done) the claims it is about."""
    audited = st.done(S.AUDIT)
    rows = [
        (S.REVIEW, audited and not st.to_review, _review(st), _claims(st.to_review, True)),
        (S.RERUN, audited and not st.stale, _rerun(st), ""),
        (S.CONFIRM, st.done(S.CONFIRM), _confirm(st), ""),
    ]
    if st.next_step in (S.CLAIMS, S.AUDIT):
        rows.insert(0, (S.AUDIT, False, _audit(st), ""))
    if st.next_step == S.CLAIMS:
        they = "it is" if st.undecided == 1 else "they are"
        said = f"{st.undecided_wait}. No audit can start before {they} decided."
        rows.insert(0, (S.CLAIMS, False, said, ""))
    if st.next_step == S.CONFIRM:
        rows[-1] = (*rows[-1][:3], _claims(st.to_confirm))
    now = next((n for n, done, *_ in rows if not done), None)
    return (
        "<ol class='rep-steps'>"
        + "".join(
            f"<li{' aria-current=step' if n == now else ''}>"
            f"{k.mark(n, 'done' if done else 'now' if n == now else '')}"
            f"<div><h3>{S.STEPS[n]}</h3><p>{said}</p></div>{claims}</li>"
            for n, done, said, claims in rows
        )
        + "</ol>"
    )


def _audit(st: S.Standing) -> str:
    if st.busy and st.partial:
        return f"Running now. {len(st.judged)} of {k.count(len(st.states), 'claim')} finished"
    if st.busy:
        return "Running now. The verdicts below are the last audit's"
    if st.partial:
        return (
            f"It stopped after {len(st.judged)} of {k.count(len(st.states), 'claim')}. Nothing it "
            "finished is lost: it goes on from there."
        )
    if st.zones:
        return f"{e(st.why_again)} Answer first, then run the audit again."
    return f"{e(st.why_again)} Only an audit looks up the records again."


def _review(st: S.Standing) -> str:
    if st.to_review:
        whole = len(st.judged) == len(st.states)
        of = k.count(len(st.judged), "claim" if whole else "audited claim")
        if len(st.waiting) > len(st.to_review):  # a verdict to bring up to date needs them too
            return f"{st.need}."
        return f"{len(st.to_review)} of {of} left"
    if not st.done(S.AUDIT):
        return "No claim waits for you now"
    # support on a claim that is Supported already may stay undecided: the report says so
    over = st.open_records
    said = (
        f"No claim waits for you. {st.settled_open}, and the report shows "
        f"{'it' if over == 1 else 'them'} so."
        if over
        else "Every record is decided."
    )
    blind = [x.name for x in st.states if x.untested]
    if blind:
        one = len(blind) == 1
        said += (
            f" {e(k.listed(blind)) if len(blind) <= LISTED else k.count(len(blind), 'claim')} "
            f"{'was' if one else 'were'} not tested: no check settles {'it' if one else 'them'}."
        )
    return said


def _rerun(st: S.Standing) -> str:
    if not st.done(S.AUDIT):
        return "The audit sets each verdict"
    at = e(k.clock(str((st.run or {}).get("started_at_utc") or "")))
    if st.stale:
        return f"<b class='rep-ink'>Out of date.</b> {_since(st)}, {at}"
    return f"Up to date. Last updated {at}"


def _confirm(st: S.Standing) -> str:
    n, left = len(st.judged), st.to_confirm
    settled = _settled(st.judged)
    if left:
        return (
            f"{n - len(left)} of {n} {settled}. The report prints your name and the time beside "
            "each verdict you confirm."
        )
    by = dict.fromkeys(
        typed(str(x.decision.confirmed_by).removeprefix("expert:")) for x in st.judged if x.decision
    )
    return (
        f"{n} of {n} {settled} by {k.listed(by)}. The report prints the name and the time beside "
        "each."
    )


def _claims(states: tuple[ClaimState, ...], records: bool = False) -> str:
    """The first claims a step is about, each opened by its name: its words, what waits on it
    (records) or its verdict to confirm, and the verdict the audit gave it. A cell of its own in
    the step, so that on a phone the list starts at the edge of the card."""
    if not states:
        return ""
    rows = "".join(
        f"<li><a href='{e(S.claim_href(x))}{'' if records else '#verdict'}'>{e(x.name)}</a>"
        f"<span>{q(x.claim.text)}{f'<small>{e(S.ask(x))}</small>' if records else ''}</span>"
        f"{_verdict(x)}</li>"
        for x in states[:LISTED]
    )
    more = len(states) - LISTED
    rest = f"<p>{more} more. <a href='/claims'>See all on Claims</a></p>" if more > 0 else ""
    return f"<div class='rep-open'><ul class='k-claims'>{rows}</ul>{rest}</div>"


def _verdict(st: ClaimState) -> str:
    """The verdict's whole name with its mark, as the report prints it."""
    return (
        f"<span class='verdict {_vcls(st)}'>{icon(_verdict_icon(st))}"
        f"<span class='w'>{e(st.label)}</span></span>"
    )


# ---------------------------------------------------------------- saving


def _save_card(st: S.Standing, save: Save) -> str:
    """Step 9 while an earlier one is open. A copy can be saved at any time, so the card says what
    a copy saved now would not hold."""
    unread = len(st.states) - len(st.judged)
    old = "A copy saved now prints verdicts that are out of date, and says so."
    if st.next_step == S.RERUN:
        said = f"<b>Re-run the verdicts first.</b> {old}"
    elif st.next_step in (S.CLAIMS, S.AUDIT):
        audit = "finish the audit" if st.partial else "run the audit again"
        if st.busy:
            first = "The audit is running"
        elif st.next_step == S.CLAIMS:
            first = f"Check the claims and {audit} first"
        elif st.zones and not st.partial:
            first = f"Answer and {audit} first"
        else:
            first = f"{audit[:1].upper()}{audit[1:]} first"
        if unread:
            old = (
                f"A copy saved now prints {k.count(unread, 'claim')} with no verdict, and says so."
            )
        elif st.busy:
            old = "A copy saved now prints the verdicts of the last one that finished."
        elif st.zones and not (st.overtaken or st.stale):
            old = "A copy saved now lists what is not answered in its Limitations."
        said = f"<b>{first}.</b> {old}"
    else:
        said = "Save a copy any time. It shows the case as it stands now."
    return (
        "<section class='k-card rep-save' id='save' aria-labelledby='save-h'>"
        f"<h2 id='save-h'>{k.mark(S.SAVE)}Save the report</h2><p>{said}</p>"
        f"{_file('Save the report', save)}</section>"
    )


def _last_step(page: Page, save: Save) -> str:
    """Nothing waits any more: saving the report is the one thing left, or it is done."""
    if save.current:
        return (
            "<section class='k-next rep-kept' id='save' aria-labelledby='save-h'>"
            "<h2 id='save-h'>The report is saved</h2>"
            "<p>Keep a copy of what you hand over. It prints the last hash of the audit log, so "
            "you can show later whether an earlier entry changed. If you change a decision, "
            f"re-run the verdicts and save the report again.</p>{_file('Save it again', save)}"
            "</section>"
        )
    return (
        "<section class='k-next' id='save' aria-labelledby='save-h'>"
        f"<p class='step'>Next: step {S.SAVE} of {len(S.STEPS)}</p>"
        "<h2 id='save-h'>Save the report</h2>"
        "<p>Read it through before it goes out. Decided does not mean proven: the report prints "
        f"its limits with its verdicts.</p>{_file('Save the report', save, bool(page.expert))}"
        "</section>"
    )


def _file(words: str, save: Save, primary: bool = False) -> str:
    """What to know before the file is saved, the button that saves it, the last copy, and where
    the file goes."""
    where = (
        "It goes to your Downloads folder as"
        if save.window
        else "Your browser saves it, in its Downloads folder unless you chose another, as"
    )
    return (
        f"<p class='rep-warn'>{icon('warn')}<span>{SAVED_PLAIN}</span></p>"
        + k.button(DOWNLOAD, f"{icon('save')}{words}", primary)
        + (_last(save.last) if save.last is not None else "")
        + f"<p class='rep-fine'>One file that opens in any browser. {where} "
        f"<span class='mono'>{value(save.name)}</span>. Mabillon sends it to no one.</p>"
        "<p class='rep-fine'><b>To print it or make a PDF:</b> open the saved file in your "
        "browser, then press Cmd+P on a Mac or Ctrl+P on Windows.</p>"
    )


def _last(copy: Copy) -> str:
    """When the last copy was made, and whether it still shows the case. Only a copy Mabillon's
    own window saved is called one that is there: a browser does not say what it did."""
    at = e(k.clock(copy.at, seconds=False))
    after = (
        "The case changed after it, so it is out of date."
        if copy.changed
        else "Nothing has changed since."
    )
    return (
        f"<p class='rep-last'>{icon('check' if copy.kept and not copy.changed else 'info')}"
        f"<span><b>Last copy{'' if copy.kept else ' made'}: {at}.</b> {after}</span></p>"
    )


# ---------------------------------------------------------------- what the report says


_SUPPORT = {
    "v-supchk": "Every key part passed Mabillon's code checks. No AI label and no reviewer was "
    "used.",
    "v-supcou": "A defense lawyer, not an expert, accepted records behind it. That is work "
    "product, not an expert's opinion.",
    "v-supai": "The AI reviewer accepted the records. No expert has.",
}


def _says(conn: sqlite3.Connection, page: Page, st: S.Standing) -> str:
    """Each verdict name the report's Summary prints, with its count and what it rests on."""
    groups: dict[str, list[ClaimState]] = {}
    for x in sorted(st.states, key=_order):
        groups.setdefault(x.label, []).append(x)
    later, near = _later(conn, st), _agent(conn, st.run).near_after
    rows = ""
    for each in groups.values():
        said, behind = _rests(st, each), _behind(page, each, later, near)
        if said and behind:
            said = said.removesuffix(".") + ". "
        # the green of a Supported mark stands for every claim in the row, so the weakest has it
        rows += (
            f"<li><b>{len(each)}</b><span class='k-plain'>{_verdict(min(each, key=_earned))}</span>"
            f"<small>{said}{behind}</small></li>"
        )
    count = k.count(len(st.states), "claim")
    head = k.group("What it says now", count, _prepared(conn, page), id="says")
    return f"<section aria-labelledby='says'>{head}<ul class='rep-tally'>{rows}</ul></section>"


def _order(st: ClaimState) -> tuple:
    """Contradicted first, then what waits on an expert, Unproven, Supported, no verdict."""
    group = ("con", "unp", "sup", "not").index(_verdict_group(st))
    waits = 0 if st.css in ("v-confirm", "v-await") else 1
    support = ("v-sup", "v-supchk", "v-supcou", "v-supai")
    kind = support.index(st.css) if st.css in support else 0
    set_ = st.decision is not None and st.decision.override_note is not None
    return group, waits, st.untested, kind, set_, st.label


def _rests(st: S.Standing, each: list[ClaimState]) -> str:
    """What a verdict name means here, and what these claims' verdicts rest on."""
    x, one = each[0], len(each) == 1
    if x.incomplete:
        return f"The audit has not finished {'it' if one else 'them'}: no verdict yet"
    if _verdict_group(x) == "not":
        return (
            "Not in the last audit: no verdict yet"
            if x.decision is None
            else "No verdict was decided: the rules were not written yet"
        )
    if x.decision is not None and x.decision.override_note is not None:
        return "An expert set this verdict, with a reason"
    if x.css == "v-con":
        return _against(each)
    if x.css == "v-confirm":
        return "Counts as Unproven until an expert confirms what contradicts it"
    if x.css == "v-await":
        waiting = {
            i.record_id for c in each for i in S.open_items(c) if i.stance == Stance.SUPPORTS
        }
        return (
            "Counts as Unproven until an expert accepts its "
            f"{'record' if len(waiting) == 1 else 'records'}"
        )
    if x.untested:
        return f"No check settles {'it' if one else 'them'}"
    if x.css == "v-sup":
        return (
            f"An expert accepted the records{' behind it' if one else ' behind each one'}"
            if st.next_step == S.SAVE
            else "An expert accepted the records. You confirm the verdict itself in step "
            f"{S.CONFIRM}."
        )
    if x.css in _SUPPORT:
        return e(_SUPPORT[x.css])
    return "Not established either way. It does not mean the claim is false."


def _against(each: list[ClaimState]) -> str:
    """How many Contradicted claims rest on each thing that goes against one, or on several."""
    rests = Counter(grounds(x) for x in each)
    named = {words for by in rests for words in by}
    said = []
    for by, n in sorted(rests.items(), key=lambda r: (len(r[0]), [*map(GROUNDS.index, r[0])])):
        both = len(by) == len(named) == 2 and all((words,) in rests for words in by)
        said += [f"{n} by {'both' if both else k.listed(by)}"] if by else []
    return ", ".join(said)


def _later(conn: sqlite3.Connection, st: S.Standing) -> dict[str, tuple[str, str]]:
    """What an expert decided on records after the last update: evidence item -> (status, who)."""
    if st.run is None or not any(x.decided_after_run for x in st.judged):
        return {}
    rows = conn.execute(
        "SELECT evidence_id, status, reviewer FROM evidence_reviews"
        " WHERE reviewer_kind = 'expert' AND decided_at_utc > ? ORDER BY seq",
        (st.run["started_at_utc"],),
    )
    return {str(item): (str(status), str(who)) for item, status, who in rows}


def _behind(
    page: Page, each: list[ClaimState], later: dict[str, tuple[str, str]], near: frozenset[str]
) -> str:
    """The claims of one row whose verdict is not current: changed, or decided on since. A
    change to the whole case marks every claim, and the steps say that once. near: the claims with
    an answer on a near miss since."""
    out = []
    new = [x for x in each if x.edited_after_run]
    if new:
        its = "its" if len(new) == 1 else "their"
        each_way = {S.changed(x)[1] for x in new}
        what = each_way.pop() if len(each_way) == 1 else "words or type"
        out.append(f"{_which(new)} not current: {its} {what} changed after the last audit.")
    parts = [x for x in each if x.parts_unread and not x.edited_after_run]
    if parts:
        its = "its" if len(parts) == 1 else "their"
        out.append(
            f"{_which(parts)} not current: the last update did not read what was decided on"
            f" {its} parts."
        )
    old = [x for x in each if x.decided_after_run and not (x.edited_after_run or x.parts_unread)]
    if old:
        its, it = ("its", "it") if len(old) == 1 else ("their", "them")
        items = [i for x in old for i in x.evidence if i.id in later]
        who = "you" if {later[i.id][1] for i in items} == {f"expert:{page.expert}"} else "an expert"
        done = {later[i.id][0] for i in items}
        did = done.pop() if done in ({"accepted"}, {"dismissed"}) else "decided"
        what = f"{its} record" if len({i.record_id for i in items}) == 1 else f"{its} records"
        if not items:  # what the claims waited on was a check or a near miss, not a record
            each_was = {"a near miss" if x.claim.id in near else "a failed check" for x in old}
            did = "answered" if each_was == {"a near miss"} else "decided"
            what = f"{' or '.join(sorted(each_was))} on {it}"
        out.append(f"{_which(old)} not current: {who} {did} {what} after the last update.")
    return " ".join(out)


def _which(claims: list[ClaimState]) -> str:
    """The claims by name with their verb: "C05 is", "C05 and C16 are", "9 of these are"."""
    names = e(k.listed(x.name for x in claims)) if len(claims) <= LISTED else None
    return f"{names or f'{len(claims)} of these'} {'is' if len(claims) == 1 else 'are'}"


def _prepared(conn: sqlite3.Connection, page: Page) -> str:
    """Who the report says prepared it, and who made the decisions on records: they need not be
    the same person."""
    lead = (
        f"Prepared by {typed(page.expert)}."
        if page.expert
        else "No name yet, so the report says &quot;examiner not named&quot;."
    )
    asked = reworded.asked(conn)  # rows an audit wrote, whoever they name
    each_one = Counter(
        (kind, who)
        for rid, kind, who in conn.execute(
            "SELECT id, reviewer_kind, reviewer FROM evidence_reviews WHERE reviewer_kind != 'ai'"
        )
        if rid not in asked
    )
    rows = [(*by, n) for by, n in sorted(each_one.items(), key=lambda x: (-x[1], x[0][1]))]
    own = [n for kind, who, n in rows if (kind, who) == ("expert", f"expert:{page.expert}")]
    others = [
        (("counsel " if kind == "counsel" else "") + typed(who.split(":", 1)[-1]), n)
        for kind, who, n in rows
        if (kind, who) != ("expert", f"expert:{page.expert}")
    ]
    total = sum(n for _kind, _who, n in rows)
    if not total:
        return f"{lead} No record has been decided yet."
    all_ = f"the {k.count(total, 'decision')} on records"
    if not own:
        if len(others) == 1:
            be = "is" if total == 1 else "are"
            return f"{lead} {all_[:1].upper()}{all_[1:]} {be} by {others[0][0]}."
        each = ", ".join(f"{who} {n:,}" for who, n in others)
        return f"{lead} {all_[:1].upper()}{all_[1:]} are by others: {each}."
    if not others:
        return f"{lead[:-1]}, who also made {all_}."
    each = k.listed(
        [f"{own[0]:,} {'is' if own[0] == 1 else 'are'} by {typed(page.expert)}"]
        + [f"{n:,} by {who}" for who, n in others]
    )
    return f"{lead} Of {all_}, {each}."


# ---------------------------------------------------------------- the limits it prints


def _limits(conn: sqlite3.Connection, held: S.Held) -> str:
    rows = "".join(f"<li>{x}</li>" for x in _main_limits(conn, held))
    line = "The main ones. The report prints every limit in full."
    head = k.group("Limits it prints", line=line, id="limits")
    return f"<section aria-labelledby='limits'>{head}<ul class='rep-limits'>{rows}</ul></section>"


def _main_limits(conn: sqlite3.Connection, held: S.Held) -> list[str]:
    """The limits that bear on every verdict of this case, the heaviest first. Each one is here
    only when the report's Limitations (core/report/html.py) say it for this case."""
    out = []
    if held.untested:
        come = "comes" if held.untested == 1 else "come"
        out.append(
            f"{_files(held.untested, held.reports)} {come} from an untested export format. Check "
            "results against the source tool."
        )
    read = coverage.summaries(conn)
    unproved = [c.file_name for c in read if c.format_unverified]
    if unproved:
        out.append(
            f"The part of Mabillon that read {_named(unproved)} is not yet verified. Compare each "
            "record the report cites from there with the source tool."
        )
    short = [c.file_name for c in read if any(i.code != "format_unverified" for i in c.attention)]
    if short:
        out.append(
            f"Mabillon did not read all of {_named(short)}. The report lists what it did not read."
        )
    for n, (why, they) in enumerate(_not_whole(held)):
        ask = "" if n else f" {REQUEST}"
        out.append(f"{why}, so {they} cannot show that something is absent.{ask}")
    users = conn.execute(
        "SELECT p.name, d.label FROM stipulations s JOIN persons p ON p.id = s.person_id"
        " JOIN devices d ON d.id = s.subject_id WHERE s.status = 'confirmed' ORDER BY d.id"
    ).fetchall()
    nobody = "Nobody has said who used each phone"
    if conn.execute("SELECT 1 FROM stipulations WHERE status = 'rejected' LIMIT 1").fetchone():
        nobody = "What was said of who used each phone was withdrawn"
    out.append(
        f"Who used {'the phone' if len(users) == 1 == held.reports else 'each phone'} is a "
        "stipulation, not a finding: "
        + " ".join(f"{q(name)}, {q(phone)}." for name, phone in users)
        if users
        else f"{nobody}, so a finding that names a person does not establish who used it."
    )
    links = conn.execute(
        "SELECT COUNT(*) FROM identity_links WHERE status = 'confirmed'"
    ).fetchone()[0]
    if links:
        out.append(
            f"Who uses {'an account' if links == 1 else f'{links} accounts'} is an expert's "
            "decision, not a finding. <a href='/identities'>See People and accounts</a>"
        )
    out.append("A search that finds nothing does not show that something did not happen.")
    return out


def _files(n: int, of: int) -> str:
    """Which phone files a limit is about: "Both phone files", "1 of 3 phone files"."""
    if n < of:
        return f"{n} of {of} phone files"
    return {1: "The phone file", 2: "Both phone files"}.get(n, f"All {n} phone files")


def _named(names: list[str]) -> str:
    return k.listed(q(n) for n in names) if len(names) <= 2 else f"{len(names)} phone files"


def _not_whole(held: S.Held) -> list[tuple[str, str]]:
    """Each reason the phone files cannot show that something is absent, with "it" or "they" for
    the files it is about; none when every one is a full extraction."""
    out = []
    if held.curated:
        be, them, they = (
            ("is a curated report", "it", "it")
            if held.curated == 1
            else ("are curated reports", "them", "they")
        )
        which = _files(held.curated, held.reports)
        out.append((f"{which} {be}: whoever made {them} chose which records went in", they))
    if held.unknown:
        hold, they = ("holds", "it") if held.unknown == 1 else ("hold", "they")
        which = _files(held.unknown, held.reports)
        which = which[:1].lower() + which[1:]
        out.append((f"Mabillon cannot tell whether {which} {hold} every record", they))
    return out


# ---------------------------------------------------------------- what is in it


_PARTS = (
    ("Summary", "How many claims got each verdict."),
    (
        "Limitations",
        "Every limit in full: who stated what, which files are curated or untested, and what each "
        "verdict and tier means.",
    ),
    (
        "Claims",
        "Each claim whole: its verdict, why, what has to be true, what was searched, and each "
        "record with its tier and who decided it.",
    ),
    (
        "Searches and coverage",
        "For counts and claims of no contact: what was searched, and what each file covers.",
    ),
    (
        "Timeline check",
        "Each date the document states, next to the phone records. In Mabillon: "
        "<a href='/timeline'>Timeline</a>.",
    ),
    (
        "Quiet stretches",
        "Long stretches with no records in one app or on one phone. In Mabillon: "
        "<a href='/gaps'>Gaps in the records</a>.",
    ),
    (
        "Context Restore",
        "The messages an exhibit shows, found in the phones and put back in their conversation. In "
        "Mabillon: <a href='/exhibits'>Exhibits</a>.",
    ),
    (
        "Selection audit",
        "What the document quotes and the messages around each quote, then the draft request for "
        "the full extractions. In Mabillon: <a href='/selection'>Quoted messages</a>.",
    ),
    (
        "Sources, Names",
        "Every file with its SHA-256 hash, and the case ids behind the names the report uses.",
    ),
    (
        "What can be checked again, Versions, Run",
        "Which rules, versions and models were used, so another expert can check the work.",
    ),
    (
        "Audit log",
        "Every decision, with who made it and when, and the log's last hash: with the copy you "
        "hand over, you can show later whether an earlier entry changed. In Mabillon: "
        "<a href='/log'>Audit log</a>.",
    ),
    ("Appendix", "Each verdict's exact rule text and ids."),
)
_WITHHELD = (
    "Withheld model rationales",
    "Reasons the AI gave that use a word Mabillon does not print, and who acknowledged each.",
)
_ACTIVITY = (
    "Examiner activity",
    "Which claims were opened, when, and for how long. In Mabillon: "
    "<a href='/activity'>Examiner activity</a>.",
)


def _parts(conn: sqlite3.Connection, st: S.Standing) -> str:
    """The report's parts in its own order, and whether the examiner's activity is one of them."""
    parts = list(_PARTS)
    if any(x.withheld for x in st.states):
        parts.insert(1, _WITHHELD)
    change = "<a href='/activity'>Change it on Examiner activity</a>"
    if activity.in_report(conn):
        parts.insert(-1, _ACTIVITY)
        line = (
            "Examiner activity (which claims you opened, and for how long) is included. Anyone "
            f"who reads the report sees it. {change}"
        )
    else:
        line = (
            "Examiner activity (which claims you opened, and for how long) is left out. Once "
            f"included, anyone who reads the report sees it. {change}"
        )
    each = k.facts(parts, "rep-parts")
    title = "Each part of the report, and what it holds"
    return k.group("What is in it", line=line) + k.folds(k.fold(title, each, count=len(parts)))


# ---------------------------------------------------------------- before any claim has a verdict


_NEXT = {
    S.FILES: ("", "the files", "Add the files"),
    S.AI: ("The files are in. ", "where the AI runs", "Choose where the AI runs"),
    S.CLAIMS: ("The files are in. ", "the claims", "Go to Claims"),
    S.PHONES: ("The claims are ready. ", "who used each phone", "Say who used each phone"),
    S.AUDIT: ("Everything is ready. ", "the audit", "Go to Run the audit"),
}


def _nothing(page: Page, st: S.Standing, held: S.Held) -> str:
    """No verdict yet: what this page will hold, and the next step on the way to it."""
    lead = bool(page.expert)
    will = (
        "After the audit, this is where you see what still waits for you, and where you read, "
        "save and print the report. "
    )
    if st.busy:
        return k.empty(
            "The audit is running, so there is no verdict to report yet",
            will.strip(),
            k.button("/run", "See its progress", lead),
        )
    if st.run is None:
        title = "No audit has run yet, so there is no verdict to report"
        step = st.next_step
    elif st.states:
        title = "No claim has a verdict yet, so there is nothing to report"
        step = st.next_step  # the audit, or the claims proposed since, which come before it
    else:
        title = "This case has no claims, so there is no verdict to report"
        step = S.CLAIMS
    how, what, act = _NEXT[step]
    if step == S.CLAIMS and st.states:
        act = "Check the claims"  # proposed ones wait there
    return k.empty(
        title,
        f"{will}{how}Next is step {step} of {len(S.STEPS)}: {what}.",
        k.button(S.HREF[step], act, lead),
    )


def _early(conn: sqlite3.Connection, held: S.Held, s: Settings) -> str:
    """What the checks that need no audit found, each one press away. A large case names what
    each page checks and leaves the counting to that page."""
    if not held.reports:
        return ""
    rows = [
        (href, name, found)
        for href, name, found in _found(conn, held, s)
        if held.documents or href == "/gaps"  # the others compare the document with the phones
    ]
    items = "".join(
        f"<li class='k-row rep-early'><b>{name}</b><span>{found}</span>"
        f"<a class='cover' href='{href}' aria-label='Open {name}'>{icon('right')}</a></li>"
        for href, name, found in rows
    )
    line = (
        "Mabillon compared the document with the phone files without any AI. The report will "
        "print these too."
        if held.documents
        else "Mabillon went through the phone files without any AI. The report will print this too."
    )
    limit = ". ".join(why for why, _they in _not_whole(held))
    return (
        k.group("What you can read already", line=line)
        + f"<ul class='k-list'>{items}</ul>"
        + (
            k.limit(
                f"{limit}, so these pages cover what was supplied, and cannot show that something "
                f"is absent. {REQUEST}"
            )
            if limit
            else ""
        )
    )


def _found(conn: sqlite3.Connection, held: S.Held, s: Settings) -> list[tuple[str, str, str]]:
    """(address, name, what it found) for the pages that can be read before an audit."""
    days = k.count(s.gap_hours // 24, "day") if s.gap_hours % 24 == 0 else f"{s.gap_hours} hours"
    if held.messages + held.calls > COUNTED:
        return [
            ("/timeline", "Timeline", "Each date and time in the document, next to the records"),
            (
                "/selection",
                "Quoted messages",
                "The document's quotes, and the messages around them",
            ),
            (
                "/gaps",
                "Gaps in the records",
                f"Stretches of {days} or more with no records in one app. That does not show "
                "nothing was sent",
            ),
        ]
    views = compute(conn, s)
    gaps = sum(1 for g in views.gaps if g.series.scope != "thread")  # as the page leads with them
    return [
        ("/timeline", "Timeline", _dates([r.status for r in views.rows])),
        ("/selection", "Quoted messages", _quoted(conn)),
        (
            "/gaps",
            "Gaps in the records",
            f"{k.count(gaps, 'stretch', 'stretches')} of {days} or more with no records in one "
            "app. That does not show nothing was sent"
            if gaps
            else f"No stretch of {days} or more with no records in one app",
        ),
    ]


def _dates(found: list[str]) -> str:
    """found: how each date the document states compares (core/timeline/check.py)."""
    if not found:
        return "The document states no date or time Mabillon can read"
    flagged = S.flagged_dates(found)
    of = f"Of {k.count(len(found), 'date or time', 'dates and times')} in the document"
    return f"{of}, {k.listed(flagged) if flagged else 'the Timeline flags none'}"


def _quoted(conn: sqlite3.Connection) -> str:
    audit = selection_audit(conn)
    units = audit.of("document")
    if not units:
        return "The document quotes no message"
    if not any(u.passages for u in units):
        return "No quote in the document is tied to one message"
    left = totals(units, audit.same).left_out
    if not left:
        return "Every message found around the document's quotes is quoted in it"
    return (
        f"{k.count(left, 'message')} sent around the document's quotes "
        f"{'is' if left == 1 else 'are'} not quoted in it"
    )


def _save_early(st: S.Standing, held: S.Held, save: Save) -> str:
    """Before the first verdict, the report can still be read and saved: it holds the checks above
    and says that no audit has run."""
    if not held.documents and not held.reports:
        return ""  # it would hold nothing
    what = "these now, as a report" if held.reports else "a report now,"
    none = " It says that no audit has run." if st.run is None else ""
    return (
        f"<div class='k-note rep-now' id='save'>{icon('warn')}<div>"
        f"<p><b>You can save {what} without verdicts.</b>{none} "
        f"<a href='{READ}'>Read it first</a></p><p>{SAVED_PLAIN}</p>"
        + (_last(save.last) if save.last is not None else "")
        + f"</div>{k.button(DOWNLOAD, f'{icon("save")}Save the report')}</div>"
    )
