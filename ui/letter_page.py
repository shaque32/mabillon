"""Request letter (/request-letter): the draft that asks the government for each phone's full
extraction, why to ask, what happens next, and the claims that more records could change.

The letter is drawn from the one text both saved files hold (ui/letter_file.py); its words are in
core/report/letter.py. Mabillon sends it nowhere, and nothing on this page changes a case.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Sequence

from core import pipeline
from core.contracts import Assumption, CheckOutcome, Fidelity, Verdict
from core.report.fmt import e, q
from core.report.letter import SourceLine, has_evidence, needs_request
from core.review.status import ClaimState, claim_states
from ui import letter_file, standing
from ui import parts as k
from ui.icons import icon
from ui.pages import Page, _vcls, _verdict_icon, format_notices

PURPOSE = (
    "A letter asking the government for each phone's full extraction: everything the forensic "
    "tool copied from it."
)


def letter_page(conn: sqlite3.Connection, page: Page) -> str:
    page.flash = _saved(page.flash)
    notices = "" if page.stand_in else format_notices(conn)
    letter = letter_file.drafted(conn)
    if letter is None:
        body = k.head("Request letter", PURPOSE) + _none(conn)
        return page.wrap("Request letter", f"<div class='pg-letter'>{body}</div>", notices)
    text, names = letter
    blocks = letter_file.read(text, names)
    asked = needs_request(conn)
    run = pipeline.view_run(conn)
    claims = [] if run is None else _could_change(conn, claim_states(conn, run=run), asked)
    body = (
        _head(blocks)
        + "<div class='rl-cols'><div class='rl-side rl-now'>"
        + _why(conn, asked, len(claims))
        + _next(blocks, asked, again=run is not None or page.busy)
        + f"</div><div class='rl-letter'>{_paper(blocks, names)}"
        "<p class='rl-quiet'>The report you save prints this draft too.</p></div>"
        + _claims(claims, asked, run, page.busy)
        + "</div>"
    )
    return page.wrap("Request letter", f"<div class='pg-letter'>{body}</div>", notices)


def _none(conn: sqlite3.Connection) -> str:
    """No letter: nothing to ask for, or no phone file to say it of."""
    if not has_evidence(conn):
        return k.empty(
            "No phone files yet",
            "When the government gives you only part of a phone, Mabillon drafts a letter here "
            "asking for the rest.",
            k.button(standing.HREF[standing.FILES], "Add phone files", primary=True),
        )
    return k.empty(
        "No request letter needed",
        "Mabillon read every phone file in this case as a full extraction, so no letter is "
        "drafted.",
    )


_SAVED = re.compile(rf"Saved ({letter_file.NAME}[^/\\]*\.(?:docx|txt)) in (.+)\.")


def _saved(flash: tuple[str, bool] | None) -> tuple[str, bool] | None:
    """What Mabillon's own window says once it has saved the file (ui/server.py), with what to do
    with it. A browser saves it by itself and tells no page, so there nothing is said."""
    from ui.downloads import downloads_folder  # it needs ui/app.py, which needs this module

    m = None if flash is None or flash[1] else _SAVED.fullmatch(flash[0])
    if m is None:
        return flash
    where = "your Downloads folder" if m[2] == str(downloads_folder()) else m[2]
    return f"Saved {m[1]} in {where}. Next, give it to the defense lawyer.", False


# ---------------------------------------------------------------- what stands around the letter


def _blanks(blocks: Iterable[letter_file.Block]) -> int:
    return sum(run.of == "blank" for b in blocks for line in b.lines for run in line.runs)


def _head(blocks: Sequence[letter_file.Block]) -> str:
    blanks = f"<b class='rl-blank'>{k.count(_blanks(blocks), 'blank')}</b>"
    save = (
        "<div class='k-acts rl-save'>"
        + k.button("/request-letter.docx", f"{icon('save')}Save as a Word document", primary=True)
        + k.button("/request-letter.txt", "Save as text")
        + "</div>"
    )
    # its own note in the letter names them; here it stands before the buttons that save the draft
    waits = (
        k.limit(
            "This draft says nothing yet of the exhibits that must be searched again. "
            "<a href='/exhibits'>Search them on Exhibits</a>, then save it."
        )
        if letter_file.unsearched(blocks)
        else ""
    )
    return k.head(
        "Request letter",
        PURPOSE,
        k.state(f"A draft with {blanks} for the lawyer", save)
        + waits
        # not "sends nothing": in a case on the cloud model, Mabillon does send prompts to it
        + "<p class='rl-quiet'>Not legal advice. Mabillon does not send the letter. You can also "
        "select it below and copy it.</p>",
    )


def _why(conn: sqlite3.Connection, asked: Sequence[SourceLine], claims: int) -> str:
    """What the files cannot show, as far as each one says, and how much rests on that."""
    n = standing.held(conn).reports
    curated = sum(s.fidelity == Fidelity.CURATED_REPORT for s in asked)
    unstated = len(asked) - curated
    said = []
    if curated:
        one = curated == 1
        said.append(
            f"{_which(curated, n)} {'is a curated report' if one else 'are curated reports'}: "
            f"whoever made {'it' if one else 'them'} chose which records went in."
        )
    if unstated:
        one = unstated == 1
        which = (
            _which(unstated, n)
            if not curated
            else f"{unstated} more"
            if len(asked) < n
            else "The other"
            if one
            else f"The other {unstated}"
        )
        said.append(
            f"{which} {'leaves open whether it holds' if one else 'leave open whether they hold'} "
            "everything the forensic tool copied."
        )
    rest = (
        f", and <a href='#claims'>{k.count(claims, 'claim')} depend{'s' if claims == 1 else ''} "
        "on that</a>"
        if claims
        else ""
    )
    said.append(
        f"A message missing from {'it' if len(asked) == 1 else 'them'} may still be on the "
        f"phone{rest}."
    )
    return (
        f"<section aria-labelledby='why'><h2 id='why'>Why ask</h2><p>{' '.join(said)}</p></section>"
    )


def _which(some: int, n: int) -> str:
    """ "The phone file here", "Both phone files here", "2 of the 3 phone files here"."""
    if some < n:
        return f"{some} of the {n} phone files here"
    return {1: "The phone file here", 2: "Both phone files here"}.get(
        n, f"All {n} phone files here"
    )


# What each importer makes of a file (core/ingest/pick.py), and when a search of one can show that
# something is absent (core/ingest/leapp.py, core/audit/checks/absence.py).
OPENS = (
    "<details><summary>Which files Mabillon can open</summary>"
    "<p>A Cellebrite UFDR (.ufdr or .zip), or a .zip of iLEAPP or ALEAPP output. If you get the "
    "raw extraction, make one of these from it first. Cellebrite Excel and PDF reports and AXIOM "
    "reports always count as curated.</p>"
    "<p>A UFDR does not say whether it holds everything, so a search of it still cannot show that "
    "something is absent. iLEAPP or ALEAPP output of a whole file system, run with every module, "
    "can, for the apps it read in full and the dates its records cover.</p></details>"
)


# How many notes of Mabillon's a letter holds: its first and last lines, and up to four on what the
# exhibits quote (core/report/letter.py)
NUMBERS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def _next(blocks: Sequence[letter_file.Block], asked: Sequence[SourceLine], *, again: bool) -> str:
    """again: an audit of the case has run, or is running."""
    notes = sum(b.kind == "note" for b in blocks)
    remove = "remove" if notes == 2 else "read and remove"  # those in the middle ask for something
    curated = sum(s.fidelity == Fidelity.CURATED_REPORT for s in asked)
    one = curated == 1
    # only a curated report is compared with a larger file (core/selection/paired.py)
    keep = (
        f"<small>Keep the report{'' if one else 's'} you have: <a href='/selection'>Quoted messages"
        f"</a> can then list what {'it' if one else 'each one'} left out.</small>"
        if curated
        else ""
    )
    steps = (
        "<p>Give the draft to the defense lawyer</p><small>They check every detail against the "
        f"discovery, fill in the {k.count(_blanks(blocks), 'blank')}, {remove} Mabillon's "
        f"{NUMBERS.get(notes, notes)} notes, sign it and send it.</small>",
        "<p>When the files come, add them on "
        f"<a href='{e(standing.HREF[standing.FILES])}'>Set up and run</a></p>{keep}{OPENS}",
        "<p>Run the audit again</p><small>Every claim goes through the model again, which can take "
        "hours. Your decisions on records are kept.</small>"
        if again
        else "<p>Run the audit</p><small>Every claim goes through the model, which can take hours. "
        "You can run it now, and again when the files come: your decisions on records are kept."
        "</small>",
    )
    rows = "".join(f"<li>{k.mark(n)}<div>{step}</div></li>" for n, step in enumerate(steps, 1))
    return (
        "<section aria-labelledby='next'><h2 id='next'>What happens next</h2>"
        f"<ol class='rl-steps' role='list'>{rows}</ol></section>"
    )


# ---------------------------------------------------------------- the letter


def _paper(blocks: Sequence[letter_file.Block], names: str) -> str:
    """The sheet: the letter's words and nothing else, but for a tag on each note that must come
    out before it is sent. names: the lines that go at its end (ui/letter_file.py drafted)."""
    out: list[str] = []
    on_sheet = False
    for block in blocks:
        if block.kind == "note":
            where = "" if block is blocks[0] else " end" if block is blocks[-1] else " mid"
            given = f"<p>{q(names)}</p>" if names and block is blocks[-1] else ""
            out.append(
                ("</div>" if on_sheet else "")
                + f"<div class='rl-slip{where}'><span class='rl-tag'>{e(letter_file.REMOVE)}</span>"
                f"<p>{_runs(block.lines[0].runs)}</p>{given}</div>"
            )
            on_sheet = False
            continue
        out.append(("" if on_sheet else "<div class='rl-text'>") + _block(block))
        on_sheet = True
    return (
        f"<article class='rl-paper' aria-label='The draft letter'>{''.join(out)}"
        f"{'</div>' if on_sheet else ''}</article>"
    )


def _block(block: letter_file.Block) -> str:
    if block.kind == "files":
        each: list[list[letter_file.Line]] = []
        for line in block.lines:
            if line.lead.strip() or not each:  # a file's own line, with its number
                each.append([])
            each[-1].append(line)
        files = "".join(f"<div role='listitem'>{''.join(map(_fact, f))}</div>" for f in each)
        return f"<div class='rl-files' role='list'>{files}</div>"
    if block.kind == "list":
        items = "".join(f"<p role='listitem'>{_lead(ln)}{_runs(ln.runs)}</p>" for ln in block.lines)
        return f"<div class='rl-req' role='list'>{items}</div>"
    cls = {"lines": " class='rl-lines'", "subject": " class='rl-re'"}.get(block.kind, "")
    return f"<p{cls}>{'<br>'.join(_runs(ln.runs) for ln in block.lines)}</p>"


def _fact(line: letter_file.Line) -> str:
    if line.lead.strip():
        return f"<p class='rl-fn'>{_lead(line)}{_runs(line.runs)}</p>"
    name, value = line.runs[:2], line.runs[2:]  # "Device:" and the space after it
    return (
        f"<p class='rl-fact{' rl-sha' if line.is_hash else ''}'>{_runs(name)}"
        f"<span class='rl-val'>{_runs(value)}</span></p>"
    )


def _lead(line: letter_file.Line) -> str:
    return f"<span class='rl-n'>{e(line.lead.strip())} </span>"


def _runs(runs: Iterable[letter_file.Run]) -> str:
    """Words of a line: Mabillon's own, a blank in its box, and what came from a file or a person
    as a citation, so a name is never read as Mabillon's words."""
    drawn = {
        "words": e,
        "blank": lambda text: f"<b class='rl-blank'>{e(text)}</b>",
        "label": lambda text: f"<span class='rl-lab'>{e(text)}</span>",
        "value": q,
    }
    return "".join(drawn[run.of](run.text) for run in runs)


# ---------------------------------------------------------------- what more records could change

# What a claim says of the records in a stretch of time, which holds only as far as the files do:
# that there is none, that something happened, how many there are. The claim page says of the same
# ones "The report may not hold every record" (core/hypotheses/explain.py).
ABSENCE, EVENT, COUNT = "no_contact", "event", "message_count"
SHOWN = 8  # claims in view; the rest fold


def _could_change(
    conn: sqlite3.Connection, states: Iterable[ClaimState], asked: Sequence[SourceLine]
) -> list[tuple[ClaimState, str]]:
    """The claims whose verdict rests on what a file the letter names may not hold, each with why:
    first the searches that found nothing, then the events, then the counts. Not one that a record
    found contradicts: that record stays, whatever comes."""
    phones: dict[str, set[str]] = {}
    for device, source in conn.execute("SELECT id, source_id FROM devices"):
        phones.setdefault(source, set()).add(device)
    out: list[tuple[int, ClaimState, str]] = []
    for st in states:
        d = st.decision
        if d is None or st.incomplete or st.untested or pipeline.RULES_PENDING_REASON in d.reasons:
            continue
        if d.verdict is Verdict.CONTRADICTED or st.contradiction_found:
            continue
        whys = []
        for a in st.assumptions:
            files = [
                s
                for s in asked
                if not a.params.device_ids or phones.get(s.id, set()) & set(a.params.device_ids)
            ]
            if a.is_core and a.params.window and files:
                whys += _turns_on(st, a, files)
        if whys:
            order, why = min(whys)
            out.append((order, st, why))
    return [(st, why) for _, st, why in sorted(out, key=lambda each: each[0])]


def _turns_on(st: ClaimState, a: Assumption, files: Sequence[SourceLine]) -> list[tuple[int, str]]:
    """Why this part of the claim could come out otherwise with more records, and where that
    stands in the list; [] when it could not."""
    curated = [s for s in files if s.fidelity == Fidelity.CURATED_REPORT]
    noun = "report" if len(curated) == len(files) else "file"
    these = f"this {noun}" if len(files) == 1 else f"these {noun}s"
    check = next((c for c in st.checks if c.assumption_id == a.id), None)
    unsettled = f"The search could not settle it, and {these} may not hold every record."
    if a.template_id == ABSENCE:
        if check is None or check.outcome is not CheckOutcome.INCONCLUSIVE:
            return []
        if not check.detail.startswith("Found none"):
            return [(0, unsettled)]
        kind = (
            "a curated report"
            if curated
            else "a file that does not say whether it holds everything"
        )
        return [(0, f"The search found none, but {kind} cannot show that something is absent.")]
    if a.template_id == EVENT and st.decision and st.decision.verdict is not Verdict.SUPPORTED:
        covered = {c.assumption_id for c in st.decision.coverage if c.covered}
        if a.id in covered:
            return []
        if st.awaiting_expert:  # what was found waits for the examiner, so it is not "not shown"
            return [(1, f"Not settled yet, and {these} may not hold every record.")]
        return [(1, f"Not established by {these}, which may not hold every record.")]
    if a.template_id == COUNT:
        if check is None or not check.detail.startswith("Counted "):
            return [(2, unsettled)]
        if a.params.count_op == "ge" and check.outcome is CheckOutcome.PASS:
            return []  # "at least 5" holds however many more there are
        what = "calls" if "call" in a.params.channels else "messages"
        names = k.listed(q(s.file_name) for s in files)
        return [(2, f"Counted in {names}, which may leave {what} out.")]
    return []


def _claims(
    claims: Sequence[tuple[ClaimState, str]],
    asked: Sequence[SourceLine],
    run: dict | None,
    busy: bool,
) -> str:
    if run is None:
        files = "reports" if all(s.fidelity == Fidelity.CURATED_REPORT for s in asked) else "files"
        these = f"this {files[:-1]} holds" if len(asked) == 1 else f"these {files} hold"
        when = "The audit is running. When it ends" if busy else "After the audit"
        return _panel(
            "Claims the new files could change",
            f"<p>{when}, the claims that rest on what {these} are listed here. You can send the "
            "letter before that.</p>",
        )
    grows = "The audit has not finished, so this list can grow. " if run.get("partial") else ""
    if not claims:
        return _panel(
            "Claims the new files could change",
            "<p>None now. Mabillon lists a claim here when its verdict rests on a search that "
            "found nothing, on an exact count, or on an event not established, and no record found "
            f"contradicts it.</p><p class='rl-quiet'>{grows}With more records, other claims can "
            "change too.</p>",
        )
    rows = [
        f"<li><p class='rl-id k-plain'><a href='{e(standing.claim_href(st))}'>{e(st.name)}</a>"
        f"<span class='verdict {_vcls(st)}'>{icon(_verdict_icon(st))}"
        f"<span class='w'>{e(st.label)}</span></span></p>"
        f"<p>{q(st.claim.text)}</p><small>{why}</small></li>"
        for st, why in claims
    ]
    first = rows if len(rows) <= SHOWN + 1 else rows[:SHOWN]
    rest = rows[len(first) :]
    late = (
        "Something changed after the audit, so a status here can be out of date. "
        if any(st.stale for st, _ in claims)
        else ""
    )
    return _panel(
        f"{k.count(len(rows), 'claim')} the new files could change",
        f"<ul class='rl-claims' role='list'>{''.join(first)}</ul>"
        + (
            f"<details class='rl-more'><summary>{len(rest)} more claims</summary>"
            f"<ul class='rl-claims' role='list'>{''.join(rest)}</ul></details>"
            if rest
            else ""
        )
        + f"<p class='rl-quiet'>{late}{grows}This list is not in the letter. With more records, "
        "other claims can change too.</p>",
    )


def _panel(title: str, body: str) -> str:
    return (
        "<section class='rl-side' aria-labelledby='claims'>"
        f"<h2 id='claims'>{title}</h2>{body}</section>"
    )
