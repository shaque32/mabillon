"""Audit progress (/run)."""

from __future__ import annotations

import sqlite3

from core import pipeline
from core.report.fmt import e
from core.review.status import (
    claim_name,
    claim_states,
)
from ui import records as screen_records
from ui.icons import icon
from ui.pages import Page, _vcls, _verdict_icon, link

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
