"""Case overview (/): the case at a glance."""

from __future__ import annotations

import sqlite3
from collections import Counter

from core import pipeline
from core.contracts import (
    Stance,
    StipulationStatus,
)
from core.ingest import tested
from core.report.fmt import e, q
from core.report.html import (
    COVERAGE,
    EXTRACTION,
    SOURCE_KIND,
    audit_log_summary,
    build_label,
    format_notice,
    quote_check_label,
    sources,
)
from core.review import device_names
from core.review import flags as F
from core.review import withheld as W
from core.review.status import (
    ClaimState,
    claim_states,
)
from ui import records as screen_records
from ui.pages import GROUPS, Page, _support_mark, _verdict_group, link, needs_you, run_banner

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
