"""The demo text trim on Set up and run (2026-12-09): each long paragraph shows one short line,
and its full wording sits in a "Read more" fold on the same page. Nothing is cut: each test holds
the whole earlier text to a fold, and the limits (an untested format, a report that cannot show
absence, an unencrypted backup, a lost passphrase) to the visible page."""

from __future__ import annotations

import html
import re
import types

import pytest

from core.casework import jobs
from core.db import connect
from core.ingest import coverage as import_coverage
from core.ingest import tested
from core.report.html import COVERAGE, format_notice
from tests.test_read_more import app, folds, get  # noqa: F401
from ui import cases_page, setup_page
from ui.app import App


def _files(page: str) -> str:
    return page.split("<ul class='files'>", 1)[1].split("</ul><details class='fold'>", 1)[0]


def _rows(page: str) -> list[str]:
    """One block per file: each opens with its icon."""
    return ["<li><svg" + r for r in _files(page).split("<li><svg")[1:]]


def _words(markup: str) -> str:
    """Text without tags, spaces collapsed."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _shown(markup: str) -> str:
    """The words in view before any fold is opened, without tags."""
    return _words(re.sub(r"<details\b.*?</details>", "", markup, flags=re.S))


_DETAILS = re.compile(r"<details\b[^>]*>|</details>")


def in_view(markup: str) -> str:
    """The words in view before anything is opened, counting what a closed fold keeps in view:
    its own summary line. A step's closed row shows its name, its key fact and its limit chips
    there. Everything else inside a closed fold is left out, whatever it holds; a fold the page
    draws open counts whole."""
    out, depth_closed, pos = [], 0, 0
    stack: list[bool] = []
    for m in _DETAILS.finditer(markup):
        if not depth_closed:
            out.append(markup[pos : m.start()])
        pos = m.end()
        if m[0] == "</details>":
            if stack and not stack.pop():
                depth_closed -= 1
            continue
        is_open = bool(re.search(r"\sopen\b", m[0]))
        stack.append(is_open)
        if not is_open:
            if not depth_closed:  # its summary is in view
                end = markup.find("</summary>", pos)
                out.append(markup[pos:end] if end >= 0 else "")
            depth_closed += 1
    if not depth_closed:
        out.append(markup[pos:])
    return _words(" ".join(out))


def step(page: str, name: str) -> str:
    """One step of the rail, from its <li> to the next step's (or the end of the rail)."""
    at = page.index(f"<h2 id='{name}'>")
    start = page.rindex("<li class='step", 0, at)
    ends = [
        i
        for i in (page.find("<li class='step", at), page.find("</ol><h2 class='cf-head'>", at))
        if i >= 0
    ]
    return page[start : min(ends)]


def step_kind(page: str, name: str) -> str:
    """How the step is drawn: "now" (the raised card), "later" (Run, waiting), a row that
    opens in place ("row done", "row todo", "row idle"), or a quiet card that never shuts (the
    model step outside its turn: "card done", "card todo")."""
    m = re.match(r"<li class='step ([a-z ]+)'>", step(page, name))
    assert m is not None
    return m[1]


def test_in_view_keeps_a_closed_fold_s_summary_and_nothing_else_of_it():
    page = (
        "<p>a</p><details class='x'><summary>row <b>chip</b></summary><p>hidden</p>"
        "<details open><summary>inner</summary>deep</details></details>"
        "<details open><summary>s</summary>shown <details><summary>t</summary>no</details>"
        "</details><p>z</p>"
    )
    assert in_view(page) == "a row chip s shown t z"


# ---------------------------------------------------------------- files


def test_the_untested_short_line_is_the_notice_s_own_words():
    assert (
        setup_page.UNTESTED_SHORT
        == "Untested export format. Check results against the source tool."
    )
    assert setup_page.UNTESTED_SHORT.split(".")[0] in tested.NOT_TESTED
    assert tested.CHECK_STEP.strip() in setup_page.UNTESTED_SHORT


def test_a_phone_file_row_shows_its_limits_and_folds_the_rest(app: App):  # noqa: F811
    page = get(app, "/setup")
    assert app.case is not None
    conn = connect(app.case.db)
    try:
        phones = [
            r for r in conn.execute("SELECT id FROM sources") if tested.for_source(conn, r[0])
        ]
        assert len(phones) == 2
        rows = _rows(page)
        for (sid,) in phones:
            (row,) = [r for r in rows if f"<span class='mono'>{sid}</span>" in r]
            shown = _shown(row)
            folded = " ".join(_words(f) for f in folds(row))
            fc = tested.for_source(conn, sid)
            assert fc is not None and not fc.tested
            # in view: the untested notice in short and the curated report's limit
            assert setup_page.UNTESTED_SHORT in shown
            assert COVERAGE["curated_report"] in shown
            assert "has not been tested with Mabillon" not in shown
            # in the fold: the whole notice, word for word, as the report prints it
            assert format_notice(fc) in row.split("<details class='readmore'>", 1)[1]
            assert _words(format_notice(fc)) in folded
            # the clean import's headline and the records note wait in the fold
            s = import_coverage.summary(conn, sid)
            assert s is not None and s.headline in folded and s.headline not in shown
            assert "account rows kept as accounts" in folded
            assert "account rows kept" not in shown
    finally:
        conn.close()
    # The step is done, so it is one closed row: the row keeps each limit in view as a chip, in
    # the notice's and the coverage line's own words, and the rows above open under it.
    assert step_kind(page, "files") == "row done"
    row = in_view(step(page, "files"))
    assert row.startswith("Files 2 phone reports, 1 government document")
    assert (
        setup_page.UNTESTED_CHIP == "Limit: untested export format"
        and setup_page.UNTESTED_CHIP in row
    )
    assert setup_page.UNTESTED_CHIP.removeprefix("Limit: ") in tested.NOT_TESTED.lower()
    assert "Cannot show absence" in row and setup_page.NO_ABSENCE in COVERAGE["curated_report"]
    assert (
        setup_page.UNTESTED_SHORT not in row
    )  # the sentence is the first line of each file, opened
    assert f"title='{html.escape(COVERAGE['curated_report'], quote=True)}'" in step(page, "files")
    # the format notices on Set up still match the report's (tests/test_tested_formats.py):
    # one full notice per untested file, and the short line does not count as a notice
    assert len(re.findall(r"<p class='format-notice", page)) == 2


def test_an_import_with_something_to_say_keeps_its_headline_in_view(monkeypatch):
    class Summary:
        def __init__(self, headline: str, attention: tuple = (), unverified: bool = False):
            self.headline, self.attention, self.format_unverified = headline, attention, unverified

    clean = "Imported all 5 rows read from 1 tables. Nothing needs review."
    loud = [
        Summary("Unverified format. Imported all 5 rows read from 1 tables. Nothing needs review."),
        Summary("Imported 3 of 5 rows read from 1 tables. Nothing needs review."),
        Summary("Imported all 5 rows read from 1 tables; 2 parts of the report not imported. "
                "Nothing needs review."),
        Summary(clean, unverified=True),
    ]  # fmt: skip
    for s in loud:
        monkeypatch.setattr(import_coverage, "summary", lambda _c, _s, s=s: s)
        shown, folded = setup_page._import_coverage(None, "src:x")  # type: ignore[arg-type]
        assert s.headline in shown and folded == ""
    monkeypatch.setattr(import_coverage, "summary", lambda _c, _s: Summary(clean))
    assert setup_page._import_coverage(None, "src:x") == ("", f"<p>{clean}</p>")  # type: ignore[arg-type]


def test_the_records_note_stays_beside_the_count_when_its_headline_is_in_view(
    app: App,  # noqa: F811
    monkeypatch,
):
    """A note that explains why Records differs from the import headline folds only with that
    headline: where the headline shows (an unverified format, something to review), so does it."""
    monkeypatch.setattr(
        setup_page,
        "_import_coverage",
        lambda conn, sid: ("<p>Unverified format. Imported.</p>", ""),
    )
    page = get(app, "/setup")
    rows = [r for r in _rows(page) if "account rows kept as accounts" in r]
    assert len(rows) == 2
    for row in rows:
        assert "account rows kept as accounts" in _shown(row)
        assert "<span class='muted rec-note'>" in row
    # and the step's closed row says an import has something to read
    assert setup_page.IMPORT_CHIP in in_view(step(page, "files"))
    monkeypatch.undo()
    assert setup_page.IMPORT_CHIP not in get(app, "/setup")  # a clean import: no such chip


# ---------------------------------------------------------------- the model, run the audit


def test_not_checked_yet_shows_and_how_the_check_runs_folds(app: App):  # noqa: F811
    saved, app.model_check = app.model_check, lambda *a, **k: None  # any check: not run yet
    try:
        page = get(app, "/setup")
    finally:
        app.model_check = saved
    model = step(page, "model")
    assert step_kind(page, "model") == "now"  # the demo has not chosen where its AI runs
    assert "Local model not checked yet" in in_view(model)
    assert "9 GB" not in in_view(model)
    fold = model.split("<details class='fold' id='local-model'>", 1)[1].split("</details>", 1)[0]
    assert (
        "Not checked yet. The audit checks the model before it starts, or check it now (the "
        "first check reads the whole 9 GB file, a minute or two)." in html.unescape(fold)
    )
    assert "Check the model now</button>" in fold


def test_a_failed_model_check_is_never_left_folded(app: App, monkeypatch):  # noqa: F811
    real = setup_page.setup_page
    lines = [("ok", "The model file is there."), ("fail", "The model file's SHA-256 is wrong.")]
    monkeypatch.setattr(
        setup_page,
        "setup_page",
        lambda c, pg, **kw: real(
            c,
            pg,
            **{
                **kw,
                "model_ok": False,
                "model_lines": lines,
                "model_note": "The model failed its check just now. The audit cannot run until "
                "it passes.",
            },
        ),
    )
    page = get(app, "/setup")
    shown = in_view(step(page, "model"))
    assert "Local model failed its check" in shown
    assert "The model file's SHA-256 is wrong." in shown
    assert "The audit cannot run until it passes." in shown
    assert "the model failed its check. See step 4." in in_view(step(page, "run"))


def test_the_estimate_shows_its_total_and_folds_how_it_was_worked_out(app: App, monkeypatch):  # noqa: F811
    # the wording depends on this computer's own speed file, so the test pins the source
    elsewhere = "measured on a 24 GB Mac with the 14B model; not this computer"
    monkeypatch.setattr(jobs, "seconds_per_call", lambda *a: (43.0, elsewhere))
    run = get(app, "/setup").split("<h2 id='run'>", 1)[1]
    shown = _shown(run)
    m = re.search(
        r"Rough estimate for 23 claims: ([^.,(]+), not measured on this computer\.", shown
    )
    assert m is not None  # a time measured elsewhere says so in view
    assert "model calls per claim" not in shown
    (full,) = [f for f in folds(run) if f.startswith("<p>Rough estimate")]
    assert f"Rough estimate for 23 claims: {m[1]} (about" in full
    assert "not this computer)." in full


def test_a_time_measured_on_this_computer_drops_the_caveat(app: App, monkeypatch):  # noqa: F811
    here = "measured on this computer (45 calls, 2026-12-01)"
    monkeypatch.setattr(jobs, "seconds_per_call", lambda *a: (40.0, here))
    shown = _shown(get(app, "/setup").split("<h2 id='run'>", 1)[1])
    assert re.search(r"Rough estimate for 23 claims: [^.,(]+\.", shown)
    assert "not measured on this computer" not in shown


def test_a_cloud_estimate_never_borrows_the_local_models_source(app: App, monkeypatch):  # noqa: F811
    """The cloud rate is a constant from a test run: it is not credited to this computer's own
    speed file or to the Mac the local model was timed on."""
    here = "measured on this computer (45 calls, 2026-12-01)"
    monkeypatch.setattr(jobs, "seconds_per_call", lambda *a: (40.0, here))
    monkeypatch.setattr(App, "_cloud_choice", lambda self, conn: types.SimpleNamespace(use=True))
    run = get(app, "/setup").split("<h2 id='run'>", 1)[1]
    assert re.search(
        r"Rough estimate for 23 claims: [^.,(]+, not measured on this computer\.", _shown(run)
    )
    (full,) = [f for f in folds(run) if f.startswith("<p>Rough estimate")]
    assert "cloud model calls per claim" in full
    assert "measured in a test run on the cloud model; not this computer)." in full
    assert "24 GB Mac" not in full and here not in full


def test_running_a_finished_audit_again_points_to_re_run_verdicts_and_folds_the_rest(app: App):  # noqa: F811
    run = get(app, "/setup").split("<h2 id='run'>", 1)[1]
    shown = _shown(run)
    assert re.search(
        r"This case was audited on \S+\. To apply decisions you made since, use Re-run "
        r"verdicts instead\.",
        shown,
    )
    assert "for hours" not in shown  # the rest waits in the fold
    assert any(
        "Running it again sends every claim through the model again, for hours; your evidence "
        "decisions are kept. To apply decisions you made since, use Re-run verdicts in the "
        "Verdicts are out of date banner instead (rules only, no model)." in f
        for f in folds(run)
    )
    assert "Run the full audit again" in shown


# ---------------------------------------------------------------- backup, encryption, recovery


BACKUP_FULL = (
    "Makes a new folder with a verified copy of this case: its database, audit log, settings and "
    "file copies. {kept} Copy that folder to a drive kept off this computer. To restore, copy the "
    "backup folder whole into the cases folder; it opens as a case."
)
PLAIN_KEPT = "This case is not encrypted, so neither is its backup."
SEALED_KEPT = "The backup stays encrypted and opens with the same passphrase or recovery key."


def _row_and_body(out: str) -> tuple[str, str]:
    """A case-file row that opens in place: what its closed row shows, and what it opens to."""
    assert out.startswith("<details class='cfold'>") and out.endswith("</details>")
    summary, body = out.split("</summary>", 1)
    return _words(summary), html.unescape(body)


def test_backup_shows_one_line_and_keeps_the_unencrypted_warning_in_view(app: App):  # noqa: F811
    page = get(app, "/setup")
    backup = (
        "<details class='cfold'>"
        + page.split("<h2 id='backup'>", 1)[0].rsplit("<details class='cfold'>", 1)[1]
        + "<h2 id='backup'>"
        + page.split("<h2 id='backup'>", 1)[1].split("</details>", 1)[0]
    )
    row, body = _row_and_body(backup + "</details>")
    assert f"A verified copy of this case in a new folder. {PLAIN_KEPT}" in row
    assert "drive kept off this computer" not in row
    assert BACKUP_FULL.format(kept=PLAIN_KEPT) in body
    assert f"A verified copy of this case in a new folder. {PLAIN_KEPT}" in in_view(page)
    assert 'action="/case/backup"' in body  # the form opens under the warning, not apart from it


def test_an_encrypted_backup_folds_its_reassurance_with_the_rest(app: App):  # noqa: F811
    row, body = _row_and_body(setup_page.backup_section(app._page(), False, "backups", "encrypted"))
    assert "A verified copy of this case in a new folder." in row
    assert SEALED_KEPT not in row
    assert BACKUP_FULL.format(kept=SEALED_KEPT) in body


def test_a_partly_encrypted_case_says_its_backup_is_not_all_encrypted(app: App):  # noqa: F811
    row, body = _row_and_body(setup_page.backup_section(app._page(), False, "backups", "partial"))
    partial = (
        "Encryption of this case did not finish, so part of its backup is not encrypted either."
    )
    assert partial in row
    assert SEALED_KEPT not in row + body and BACKUP_FULL.format(kept=partial) in body


def test_an_unencrypted_case_says_so_and_warns_about_the_passphrase_on_its_closed_row(
    app: App,  # noqa: F811
):
    row, body = _row_and_body(setup_page.encryption_section(app._page(), "plain", False))
    assert row.startswith("Encrypt this case This case is not encrypted")
    assert row.endswith("Mabillon cannot recover a lost passphrase.")
    # and again whole, beside the button, at the moment of acting
    form = body.split('action="/case/encrypt"', 1)[1].split("</form>", 1)[0]
    assert cases_page.PASSPHRASE_HINT in form and "<details" not in form
    assert form.index(cases_page.PASSPHRASE_HINT) < form.index("Encrypt this case</button>")


def test_warnings_about_the_passphrase_and_the_recovery_key_are_never_folded(app: App):  # noqa: F811
    """A warning at the moment of acting stays whole and in view: no Read more inside it."""
    page = app._page()
    for out in (
        setup_page.recovery_box(page, "AAAA-BBBB"),
        setup_page.recovery_box(page, None, unconfirmed=True),
        setup_page.encryption_section(page, "partial", False),
    ):
        assert "<details" not in out  # not a Read more, and not a row that opens
    assert "it cannot be shown again" in _shown(setup_page.recovery_box(page, "AAAA-BBBB"))
    assert "nothing is lost either way" in _shown(
        setup_page.encryption_section(page, "partial", False)
    )


def test_an_encrypted_case_keeps_lock_in_view_and_opens_the_passphrase_forms_in_place(
    app: App,  # noqa: F811
):
    page = app._page()
    out = setup_page.encryption_section(page, "open", False)
    shown = _shown(out)
    assert "This case is encrypted . It stays unlocked until you lock it or stop Mabillon." in shown
    assert "Lock this case now" in shown  # one click, as before
    fold = out.split("<details class='cfold'>", 1)[1]
    for action in ("/case/passphrase", "/case/recovery/new"):
        assert f'action="{action}"' in fold and f'action="{action}"' not in out.split("<details")[0]
    assert "the old one stops opening the case" in fold  # beside its button, not folded again
    assert "<details" not in fold
    # the notice about a recovery key never written down links to that row, drawn open
    notice = setup_page.recovery_box(page, None, unconfirmed=True)
    assert "href='/setup?open=encryption#encryption'" in notice
    assert "<details class='cfold' open>" in setup_page.encryption_section(
        page, "open", False, False, True
    )
    # while the key is on screen there is no Lock button, and the reason is in view
    waiting = _shown(setup_page.encryption_section(page, "open", False, key_shown=True))
    assert "Lock this case now" not in waiting and "Write down the recovery key" in waiting


# ---------------------------------------------------------------- what stays as it was


def test_a_stipulation_is_still_not_a_finding_in_view(app: App):  # noqa: F811
    page = get(app, "/setup")
    owners = step(page, "owners")
    # done, so one closed row: the limit is its chip, in the words of the sentence it opens to
    assert step_kind(page, "owners") == "row done"
    assert setup_page.STIPULATED_CHIP == "Stipulated, not a finding"
    assert "Daniel Petrov, Marcus Reyes Stipulated, not a finding" in in_view(owners)
    body = owners.split("</summary>", 1)[1]
    assert _shown(body).startswith("A stipulation you make, not a finding.")
    # opened by a form that comes back to it, the sentence is in view whole
    opened = get(app, "/setup", open="owners")
    assert "A stipulation you make, not a finding." in in_view(step(opened, "owners"))


# ---------------------------------------------------------------- the rail


def test_a_done_step_is_one_closed_row_and_the_step_that_needs_you_is_the_open_card(app: App):  # noqa: F811
    page = get(app, "/setup")
    kinds = {name: step_kind(page, name) for name, _ in setup_page.STEPS}
    assert kinds == {
        "files": "row done",
        "claims": "row done",
        "owners": "row done",
        "model": "now",  # the demo has not chosen where its AI runs
        "run": "later",
    }
    assert page.count("<li class='step now'>") == 1
    assert "<h1>1 step needs you</h1>" in page
    assert "<ol class='steps' aria-label='Steps: 3 of 5 done'>" in page
    for name in ("files", "claims", "owners"):
        assert step(page, name).startswith("<li class='step row done'><details class='panel srow'>")
    for name in ("model", "run"):  # never a fold: the choice, the consent boxes, the run button
        assert "<details class='panel" not in step(page, name)


def test_the_consent_boxes_are_whole_and_in_view_wherever_the_choice_shows(app: App):  # noqa: F811
    from core.casework import cloud as cloud_policy

    attest = f"For Fast: {cloud_policy.ATTESTATION}"
    stay = (
        f"{cloud_policy.CSAM_NOTE} This case then runs only on this computer. If unsure, tick it."
    )
    page = get(app, "/setup")
    shown = in_view(step(page, "model"))
    assert attest in shown and stay in shown
    assert "With Fast, Mabillon sends one question at a time to Anthropic." in shown
    # Chosen and able to run, the step is done, and it still does not shut: it is a quiet open
    # card, never a row, so the same two boxes stay in view, whole, with no fold between them
    # and Save the choice. Every state of the choice, the page reloading itself, and another
    # row asked open.
    real = setup_page.setup_page
    chosen = types.SimpleNamespace(
        ok=True,
        text="This case runs on this computer.",
        step="model",
        blocks=True,
        acknowledge=None,
    )
    held = types.SimpleNamespace(**{**vars(chosen), "ok": False})
    states = {
        "saved local": ({"chosen": True, "allowed": False, "csam": False}, chosen, {}, "card done"),
        "saved local, marked": (
            {"chosen": True, "allowed": False, "csam": True}, chosen, {}, "card done",
        ),
        "saved Fast": ({"chosen": True, "allowed": True, "csam": False}, chosen, {}, "card done"),
        "saved Fast, no key": (
            {"chosen": True, "allowed": True, "csam": False}, held, {}, "now",
        ),
        "a job running": (
            {"chosen": True, "allowed": False, "csam": False},
            chosen,
            {"job_kind": "audit"},
            "card done",
        ),
    }  # fmt: skip
    for name, (saved, check, more, kind) in states.items():

        def patched(c, pg, saved=saved, check=check, more=more, **kw):  # noqa: ANN001, ANN003, ANN202
            ready = [check if r.step == "model" else r for r in kw["ready"]]
            return real(c, pg, **{**kw, "cloud_case": saved, "ready": ready, **more})

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(setup_page, "setup_page", patched)
            for query in ({}, {"open": "model"}, {"open": "files"}):
                page = get(app, "/setup", **query)
                model = step(page, "model")
                assert step_kind(page, "model") == kind, name
                assert "<details class='panel" not in model, name  # the step itself never folds
                shown = in_view(model)
                assert attest in shown and stay in shown, name
                # outside every fold, open or shut: the markup before the boxes closes each
                # fold it opened, and none opens between the boxes and Save
                before, choice = model.split("<div class='consent'>", 1)
                assert before.count("<details") == before.count("</details>"), name
                assert "<details" not in choice.split("Save the choice</button>", 1)[0], name
                assert choice.count("type='checkbox'") == 2, name
                # the attestation is never pre-ticked; the other box shows what was saved
                boxes = re.findall(
                    r"<input type='checkbox' name='(\w+)' value='1'( checked)?", choice
                )
                assert boxes == [("allowed", ""), ("csam", " checked" if saved["csam"] else "")]


def test_the_model_step_is_never_a_row_while_it_holds_the_choice():
    """`_step(fold=False)` draws an open card in every state; only a step with no choice on it
    (no consent boxes) may be a row."""
    for state in ("done", "todo", "idle"):
        card = setup_page._step("model", "The model", state, "", "<p>body</p>", fold=False)
        assert card.startswith(f"<li class='step card {state}'><div class='panel'>")
        assert "<details" not in card and "<p>body</p>" in card
    assert "<details class='panel srow'>" in setup_page._step("model", "The model", "done", "", "")


def test_a_form_in_a_row_that_opens_comes_back_to_the_row_open(app: App):  # noqa: F811
    """The screen runs no scripts and the server never sees a fragment, so a form inside a
    closed row names the row, and the page draws it open again."""
    page = get(app, "/setup")
    owners = step(page, "owners")
    assert 'name="next" value="/setup?open=owners#dev-' in owners
    assert 'name="next" value="/setup#dev-' not in owners
    assert "<details class='panel srow' open>" not in page
    opened = get(app, "/setup", open="owners")
    assert step(opened, "owners").startswith(
        "<li class='step row done'><details class='panel srow' open>"
    )
    assert opened.count("<details class='panel srow' open>") == 1
    # the step that needs you is open anyway: its forms come straight back
    assert 'name="next" value="/setup#cloud"' in step(page, "model")
    # the claims table's own way back opens its row too
    assert step(get(app, "/setup", claims="1"), "claims").startswith(
        "<li class='step row done'><details class='panel srow' open>"
    )
    # and so do the case file's rows
    assert "<details class='cfold' open>" in get(app, "/setup", open="encryption")
    assert "<details class='cfold' open>" not in page


def test_rows_are_drawn_open_while_the_page_reloads_itself(app: App, monkeypatch):  # noqa: F811
    real = setup_page.setup_page
    monkeypatch.setattr(
        setup_page, "setup_page", lambda c, pg, **kw: real(c, pg, **{**kw, "job_kind": "propose"})
    )
    page = get(app, "/setup")
    assert "<meta http-equiv='refresh'" in page and "<h1>Proposing claims</h1>" in page
    assert "<details class='panel srow'>" not in page and "<details class='cfold'>" not in page
    assert page.count("<details class='panel srow' open>") == 3


def test_the_last_audit_is_a_link_to_claims_and_green_only_where_earned(app: App):  # noqa: F811
    page = get(app, "/setup")
    card = page.split("<a class='sidecard audit' href='/claims'", 1)[1].split("</a>", 1)[0]
    label = re.search(r"aria-label='(Audited \S+: [^']+)'", card)
    assert label is not None
    counts = dict((name, int(n)) for n, name in re.findall(r"(\d+) ([A-Z][a-z ]+)", label[1]))
    marks = re.findall(r"<i class='s ([^']*)'></i>", card)
    assert len(marks) == sum(counts.values()) == 23
    assert sum(m.startswith("con") for m in marks) == counts["Contradicted"]
    assert sum(m.startswith("unp") for m in marks) == counts["Unproven"]
    sup = [m for m in marks if m.startswith("sup")]
    assert len(sup) == counts["Supported"]
    # each Supported mark carries its verdict's own classes (_vcls), so the green is the one the
    # Claims page gives it and nothing else on the card is green
    assert all("v-sup" in m for m in sup)
    assert not any("v-earned" in m for m in marks if not m.startswith("sup"))
    assert "verified" not in _words(page.split("<aside class='side'", 1)[1]).lower()
    # a case never audited has no such card
    real = setup_page.setup_page
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            setup_page, "setup_page", lambda c, pg, **kw: real(c, pg, **{**kw, "audited": None})
        )
        assert "sidecard audit" not in get(app, "/setup")


def test_set_up_and_run_run_no_scripts(app: App):  # noqa: F811
    for path in ("/setup", "/run"):
        assert "<script" not in get(app, path)
