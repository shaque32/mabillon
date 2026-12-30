"""What Set up and run (/setup) keeps in view and what it folds (2026-12-09, for the five steps of
2026-12-25). A long explanation may fold, whole and on the same page. A limit never does (an
untested format, a report that cannot show absence, an unencrypted backup, a lost passphrase),
nor does what the examiner states."""

from __future__ import annotations

import dataclasses
import html
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from core.casework import cloud as cloud_policy
from core.casework import jobs
from core.contracts import SourceCoverage
from core.db import connect
from core.ingest import coverage as import_coverage
from core.ingest import tested
from core.llm.cloud import CloudConfig
from core.report.html import COVERAGE, format_notice
from core.review.status import claim_states
from tests.test_read_more import app as unnamed  # noqa: F401
from tests.test_read_more import get
from ui import cases_page, setup_files, setup_page
from ui.app import App
from ui.setup_case import OPEN, Model, Setup

STEPS = tuple(OPEN.values())  # files, model, claims, owners, run


@pytest.fixture(scope="module")
def app(unnamed: App) -> App:  # noqa: F811
    """The demo's audited case, and an examiner who has given a name."""
    unnamed.set_expert("Sam Ortiz")
    return unnamed


def _words(markup: str) -> str:
    """Text without tags, spaces collapsed."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


_DETAILS = re.compile(r"<details\b[^>]*>|</details>")


def in_view(markup: str) -> str:
    """The words in view before anything is opened, counting what a closed fold keeps in view:
    its own summary line. Everything else inside a closed fold is left out, whatever it holds; a
    fold the page draws open counts whole."""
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


def drawn(
    app: App, step: str = "", change: Callable[[Setup], Setup] | None = None, **query: str
) -> str:
    """Set up as the app draws it, with some of what it knows of the case changed."""
    real = setup_page.setup_page
    with pytest.MonkeyPatch.context() as mp:
        if change is not None:
            mp.setattr(setup_page, "setup_page", lambda c, pg, s: real(c, pg, change(s)))
        return get(app, "/setup", open=step, **query)


def having(**facts: object) -> Callable[[Setup], Setup]:
    """The same case with these facts."""
    return lambda s: dataclasses.replace(s, **facts)


def chosen(
    allowed: bool = False, csam: bool = False, by: str = "Dana Reyes", **facts: object
) -> Callable[[Setup], Setup]:
    """The same case once an examiner has said where its AI runs."""
    choice: dict[str, object] = {"chosen": True, "allowed": allowed, "csam": csam}
    if allowed:
        choice |= {"attested_by": f"expert:{by}", "attested_at": "2026-12-25T18:00:00Z"}
        facts.setdefault("cloud", cloud_policy.CloudChoice(True, "Fast", CloudConfig("no-key")))

    def change(s: Setup) -> Setup:
        ready = tuple(dataclasses.replace(r, ok=True) if r.step == "model" else r for r in s.ready)
        return dataclasses.replace(s, **{"choice": choice, "ready": ready, **facts})

    return change


def at_work(kind: str, done: int = 5, total: int = 20) -> jobs.Job:
    return jobs.Job(kind, Path("case.db"), done=done, total=total)


def opened(page: str) -> str:
    """The open step: its card, and what folds under it."""
    return page.split("<div class='su-do'>", 1)[1].split("<section class='su-file'", 1)[0]


def beside(page: str) -> str:
    """The five steps at the side, each with its fact and its limits."""
    return page.split("<div class='su-side'>", 1)[1].split("<div class='su-do'>", 1)[0]


def step_row(page: str, step: str) -> str:
    """One step of an audited case, as a row."""
    return page.split(f"<li id='{step}'>", 1)[1].split("</li>", 1)[0]


def test_in_view_keeps_a_closed_fold_s_summary_and_nothing_else_of_it():
    page = (
        "<p>a</p><details class='x'><summary>row <b>chip</b></summary><p>hidden</p>"
        "<details open><summary>inner</summary>deep</details></details>"
        "<details open><summary>s</summary>shown <details><summary>t</summary>no</details>"
        "</details><p>z</p>"
    )
    assert in_view(page) == "a row chip s shown t z"


@pytest.mark.parametrize("step", ["", *STEPS])  # "": the audited case, its steps as rows
def test_each_fold_of_a_step_says_what_it_holds_and_no_two_read_the_same(app: App, step: str):
    main = drawn(app, step).split("<main", 1)[1]
    heads = [_words(head) for head in re.findall(r"<summary>(.*?)</summary>", main, re.S)]
    assert heads and all(heads)
    assert len(set(heads)) == len(heads)


# ---------------------------------------------------------------- files


def _files(page: str) -> list[str]:
    """One block for each file of step 1."""
    return [r.split("</div></li>", 1)[0] for r in page.split("<li class='su-got'>")[1:]]


def test_the_untested_short_line_is_the_notice_s_own_words():
    assert (
        setup_files.UNTESTED_SHORT
        == "Untested export format. Check results against the source tool."
    )
    assert setup_files.UNTESTED_SHORT.split(".")[0] in tested.NOT_TESTED
    assert tested.CHECK_STEP.strip() in setup_files.UNTESTED_SHORT


def test_a_phone_file_shows_its_limits_and_folds_the_rest(app: App):
    page = get(app, "/setup", open="files")
    assert app.case is not None
    conn = connect(app.case.db)
    try:
        phones = [
            r for r in conn.execute("SELECT id FROM sources") if tested.for_source(conn, r[0])
        ]
        assert len(phones) == 2
        for (sid,) in phones:
            (file,) = [r for r in _files(page) if f">{sid}</span></span></dd>" in r]
            shown, folded = in_view(file), file.split("</summary>", 1)[1]
            fc = tested.for_source(conn, sid)
            assert fc is not None and not fc.tested
            # in view: the untested notice in short and the curated report's limit
            assert setup_files.UNTESTED_SHORT in shown
            assert COVERAGE["curated_report"] in shown
            assert "has not been tested with Mabillon" not in shown
            # in the fold: the whole notice, word for word, as the report prints it
            assert format_notice(fc) in folded
            # the clean import's headline and the records note wait in the fold
            s = import_coverage.summary(conn, sid)
            assert s is not None and s.headline in _words(folded) and s.headline not in shown
            assert "account rows kept as accounts" in _words(folded)
            assert "account rows kept" not in shown
    finally:
        conn.close()
    # the format notices on Set up still match the report's (tests/test_tested_formats.py):
    # one full notice per untested file, and the short line does not count as a notice
    assert len(re.findall(r"<p class='format-notice", page)) == 2


def test_the_files_limits_stay_in_view_wherever_the_step_is_only_listed(app: App):
    """Beside every other step, and on the audited case's own row of it."""
    short = setup_files.UNTESTED_SHORT
    curated = "Curated reports: they cannot show that something is absent."
    for step in ("model", "claims", "owners", "run"):
        shown = in_view(beside(get(app, "/setup", open=step)))
        assert short in shown and curated in shown, step
    shown = in_view(step_row(get(app, "/setup"), "files"))
    assert short in shown and "Ask for the full extractions" in shown
    assert (
        "Curated reports: whoever made them chose which records went in, so they cannot show that "
        "something is absent." in shown
    )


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
        shown, folded = setup_files._import_says(None, "src:x")  # type: ignore[arg-type]
        assert s.headline in shown and folded == ""
    monkeypatch.setattr(import_coverage, "summary", lambda _c, _s: Summary(clean))
    assert setup_files._import_says(None, "src:x") == ("", clean)  # type: ignore[arg-type]


def test_a_long_run_of_names_folds_under_its_own_words_and_its_warning_stays_in_view():
    """A LEAPP report holds hundreds of tables Mabillon does not read, and one note names them all.
    What that means for a claim stays in view; the names are one press away, none left out."""

    def says(n: int) -> tuple[import_coverage.CoverageItem, str]:
        payload = {
            "importer": "leapp",
            "not_imported": [{"name": f"Table <{i:03d}>", "records": 2} for i in range(n)],
        }
        cov = SourceCoverage(
            source_id="src:x", importer="leapp", importer_version="1.0.0", payload=payload
        )
        note = next(i for i in import_coverage.summarize(cov).items if i.code == "not_imported")
        return note, setup_files._note(note)

    def words(markup: str) -> str:
        return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<(details|p)>", " ", markup)))

    note, markup = says(420)
    warning, names = note.plain.split(" Those holding records (420): ")
    assert "420 other artifacts in the LEAPP output were not imported" in warning
    assert in_view(markup) == f"{warning} Those holding records (420)"
    assert words(markup) == f"{warning} Those holding records (420) {names}"
    assert '<span class="q">Table &lt;419&gt;</span>' in markup  # the report's words, quoted
    # a few names are quicker read than opened
    note, markup = says(12)
    assert "<details" not in markup and words(markup) == note.plain


def test_the_records_note_stays_beside_the_count_when_its_headline_is_in_view(
    app: App,
    monkeypatch,
):
    """A note that explains why the records differ from the import headline folds only with that
    headline: where the headline shows (an unverified format, something to review), so does it."""
    monkeypatch.setattr(
        setup_files,
        "_import_says",
        lambda conn, sid: ("<p>Unverified format. Imported.</p>", ""),
    )
    files = [r for r in _files(get(app, "/setup", open="files")) if "account rows" in r]
    assert len(files) == 2
    for file in files:
        assert "Unverified format. Imported. 4 account rows kept as accounts" in in_view(file)
    # and beside every other step, and on an audited case's row, an import has something to read
    said = "2 imports have something to review."
    assert said in in_view(beside(get(app, "/setup", open="owners")))
    assert said in in_view(step_row(get(app, "/setup"), "files"))
    monkeypatch.undo()
    assert "to review" not in in_view(beside(get(app, "/setup", open="owners")))  # a clean import


# ---------------------------------------------------------------- the model, run the audit


NOT_CHECKED = (
    "Not checked yet. The audit checks the model before it starts, or check it now (the first "
    "check reads the whole 9 GB file, a minute or two)."
)


def test_a_model_not_checked_yet_says_so_where_it_is_chosen_and_where_it_runs(app: App):
    saved, app.model_check = app.model_check, lambda *a, **k: None  # any check: not run yet
    try:
        model = opened(get(app, "/setup", open="model"))
        run = opened(drawn(app, "run", chosen()))
    finally:
        app.model_check = saved
    local = model.split("id='local-model'>", 1)[1].split("</div>", 1)[0]
    assert NOT_CHECKED in _words(local) and "Check the model now</button>" in local
    assert model.count("Not checked yet") == 1
    # step 5 says it again, and its words lead to the button
    assert NOT_CHECKED in in_view(run)
    assert "<a href='/setup?open=model'>check it now</a>" in run


def test_a_failed_model_check_is_never_left_folded(app: App):
    failed = Model(
        note="The model failed its check, just now. The audit cannot run until it passes.",
        lines=(("ok", "The model file is there."), ("fail", "The model file's SHA-256 is wrong.")),
        ok=False,
    )
    page = drawn(app, "model", chosen(model=failed))
    assert "Step 2 of 5: the model on this computer failed its check" in _words(page)
    shown = in_view(opened(page))
    assert failed.note in shown and "The model file's SHA-256 is wrong." in shown
    assert "The model file is there." not in shown  # what passed may fold
    assert "Check the model again</button>" in page
    # beside every other step, on the audited case's row, and where the audit starts
    side = in_view(beside(drawn(app, "claims", chosen(model=failed))))
    assert "On this computer. The model failed its check." in side
    assert "The model failed its check, just now" in in_view(
        step_row(drawn(app, "", chosen(model=failed)), "model")
    )
    run = in_view(opened(drawn(app, "run", chosen(model=failed))))
    assert failed.note in run and "See what it found, in step 2" in run


def _estimate(page: str) -> tuple[str, str]:
    """The run step's rough estimate, in view, and the fold that says how it was made."""
    step = opened(page)
    shown = step.split("<dt>Rough estimate</dt><dd>", 1)[1].split("</dd>", 1)[0]
    fold = re.search(r"<summary>How the [^<]* estimated</summary>(.*?)</details>", step, re.S)
    assert fold is not None
    assert "model calls" not in in_view(step)  # how it was worked out waits in the fold
    return _words(shown), _words(fold[1])


def test_the_estimate_shows_its_total_and_folds_how_it_was_worked_out(app: App, monkeypatch):
    # the wording depends on this computer's own speed file, so the test pins the source
    elsewhere = "measured on a 24 GB Mac with the 14B model; not this computer"
    monkeypatch.setattr(jobs, "seconds_per_call", lambda *a: (43.0, elsewhere))
    shown, full = _estimate(drawn(app, "run", chosen()))
    takes, _, caveat = shown.partition(", ")
    assert takes.startswith("about ") and caveat == "not measured on this computer"
    assert f"Rough estimate for 23 claims: {takes} (about" in full
    assert "not this computer)." in full


def test_a_time_measured_on_this_computer_drops_the_caveat(app: App, monkeypatch):
    here = "measured on this computer (45 calls, 2026-12-01)"
    monkeypatch.setattr(jobs, "seconds_per_call", lambda *a: (40.0, here))
    shown, full = _estimate(drawn(app, "run", chosen()))
    assert re.fullmatch(r"about [^.,(]+", shown) and here in full


def test_a_cloud_estimate_never_borrows_the_local_models_source(app: App, monkeypatch):
    """The cloud rate is a constant from a test run: it is not credited to this computer's own
    speed file or to the Mac the local model was timed on."""
    here = "measured on this computer (45 calls, 2026-12-01)"
    monkeypatch.setattr(jobs, "seconds_per_call", lambda *a: (40.0, here))
    shown, full = _estimate(drawn(app, "run", chosen(allowed=True)))
    assert shown.endswith(", not measured on this computer")
    assert "cloud model calls per claim" in full
    assert "measured in a test run on the cloud model; not this computer)." in full
    assert "24 GB Mac" not in full and here not in full


def test_running_a_finished_audit_again_says_what_it_costs_and_points_to_re_run_verdicts(app: App):
    for choice, long in ((chosen(), ", for hours"), (chosen(allowed=True), "")):
        shown = in_view(opened(drawn(app, "run", choice)))
        assert re.search(
            r"This case was audited on [A-Z][a-z]{2} \d+, \d{4}\. Running it again sends every "
            rf"claim through the AI again{long}; your decisions on records are kept where the "
            r"claim is unchanged and the audit asks the same question about the same record and "
            r"gets the same answer\. "
            r"To apply decisions you made since, use Re-run verdicts instead "
            r"\(rules only, no AI runs\)\.",
            shown,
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


def _case_file(page: str) -> str:
    return page.split("<section class='su-file'", 1)[1].split("</section>", 1)[0]


def _folds(page: str, id: str) -> tuple[str, str]:
    """A row of the case file that opens in place: what it shows shut, and what it opens to."""
    fold = _case_file(page).split(f"<details id='{id}'", 1)[1].split("</details>", 1)[0]
    assert fold.startswith("><summary>")  # shut
    summary, body = fold.split("</summary>", 1)
    return _words(summary.split("<summary>", 1)[1]), html.unescape(body)


def test_backup_shows_one_line_and_keeps_the_unencrypted_warning_in_view(app: App):
    for step in ("", "claims"):  # the audited case's own page, and any step's
        shut, body = _folds(get(app, "/setup", open=step), "backup")
        assert shut.endswith(f"A verified copy of this case in a new folder. {PLAIN_KEPT}")
        assert "drive kept off this computer" not in shut
        assert BACKUP_FULL.format(kept=PLAIN_KEPT) in body
        assert 'action="/case/backup"' in body  # the form opens under the warning


def test_an_encrypted_backup_folds_its_reassurance_with_the_rest(app: App):
    shut, body = _folds(drawn(app, "", having(protection="encrypted")), "backup")
    assert shut.endswith("A verified copy of this case in a new folder.")
    assert BACKUP_FULL.format(kept=SEALED_KEPT) in body


def test_a_partly_encrypted_case_says_its_backup_is_not_all_encrypted(app: App):
    shut, body = _folds(drawn(app, "", having(protection="partial")), "backup")
    partial = (
        "Encryption of this case did not finish, so part of its backup is not encrypted either."
    )
    assert partial in shut
    assert SEALED_KEPT not in shut + body and BACKUP_FULL.format(kept=partial) in body


def test_an_unencrypted_case_says_so_and_warns_about_the_passphrase_on_its_closed_row(
    app: App,
):
    shut, body = _folds(get(app, "/setup"), "encryption")
    assert shut.startswith("Encrypt this case This case is not encrypted")
    assert shut.endswith("Mabillon cannot recover a lost passphrase.")
    # and again whole, beside the button, at the moment of acting
    form = body.split('action="/case/encrypt"', 1)[1].split("</form>", 1)[0]
    assert cases_page.PASSPHRASE_HINT in form and "<details" not in form
    assert form.index(cases_page.PASSPHRASE_HINT) < form.index("Encrypt this case</button>")


KEY = "AAAA-BBBB"


@pytest.mark.parametrize("step", ["", "claims"])
def test_warnings_about_the_passphrase_and_the_recovery_key_are_never_folded(app: App, step):
    """A warning at the moment of acting stays whole and in view, whatever step is open."""
    key = drawn(app, step, having(protection="encrypted", recovery_key=KEY))
    shown = in_view(key)
    assert KEY in shown and "it cannot be shown again" in shown
    assert "Write down this case's recovery key now." in shown
    unsure = in_view(drawn(app, step, having(protection="encrypted", recovery_unsure=True)))
    assert "This case may have no usable recovery key." in unsure
    assert "without it, a lost passphrase loses the case" in unsure
    partial = drawn(app, step, having(protection="partial"))
    shown = in_view(_case_file(partial))
    assert "Encryption did not finish. Part of this case is still not encrypted." in shown
    assert "nothing is lost either way" in shown
    before = _case_file(partial).split("Finish encrypting</button>", 1)[0]
    assert "<details" not in before  # its form neither


def test_an_encrypted_case_keeps_lock_in_view_and_opens_the_passphrase_forms_in_place(
    app: App,
):
    page = drawn(app, "", having(protection="encrypted"))
    shown = in_view(_case_file(page))
    assert "This case is encrypted . It stays unlocked until you lock it or stop Mabillon." in shown
    assert "Lock this case now" in shown  # one click, as before
    shut, body = _folds(page, "passphrase")
    assert shut.endswith("Mabillon cannot recover a lost passphrase.")
    for action in ("/case/passphrase", "/case/recovery/new"):
        assert f'action="{action}"' in body and page.count(f'action="{action}"') == 1
    assert "the old one stops opening the case" in body  # beside its button, not folded again
    # the notice about a recovery key never written down links to that row, drawn open
    unsure = having(protection="encrypted", recovery_unsure=True)
    assert "href='/setup?open=encryption#encryption'" in drawn(app, "", unsure)
    assert "<details id='passphrase' open>" in drawn(app, "encryption", unsure)
    # while the key is on screen there is no Lock button, and the reason is in view
    waiting = in_view(_case_file(drawn(app, "", having(protection="encrypted", recovery_key=KEY))))
    assert "Lock this case now" not in waiting and "Write down the recovery key" in waiting


# ---------------------------------------------------------------- what the examiner states


def test_a_stipulation_is_still_not_a_finding_in_view(app: App):
    said = "It is a stipulation you make, not a finding. Every report lists it as a limitation."
    assert said in in_view(opened(get(app, "/setup", open="owners")))
    # beside the other steps with the names, and on the audited case's row
    for step in ("files", "claims", "run"):
        side = in_view(beside(get(app, "/setup", open=step)))
        assert "Daniel Petrov, Marcus Reyes Your stipulation, not a finding" in side, step
    shown = in_view(step_row(get(app, "/setup"), "owners"))
    assert re.search(
        r"Stipulated by [^.]+, not a finding\. Every report lists it as a limitation\.", shown
    )


def test_the_statement_and_the_minor_box_are_whole_and_in_view_in_every_state(app: App):
    """What the examiner states about AI is never cut or folded, and nothing folds between the
    statement and the button that saves it, whatever was chosen and while a job runs."""
    stay = (
        f"{cloud_policy.CSAM_NOTE} This case then runs only on this computer. If unsure, tick it."
    )
    no_key = {"key_problem": "no Anthropic API key is set"}
    states = {
        "not chosen": having(),
        "here": chosen(),
        "here, marked": chosen(csam=True),
        "cloud": chosen(allowed=True),
        "cloud, no key": chosen(allowed=True, **no_key),
        "an audit at work": chosen(job=at_work("audit")),
    }
    for name, change in states.items():
        step = opened(drawn(app, "model", change))
        shown = in_view(step)
        assert cloud_policy.ATTESTATION in shown and stay in shown, name
        for words in (cloud_policy.ATTESTATION, cloud_policy.CSAM_NOTE):
            before = step.split(html.escape(words), 1)[0]
            assert before.count("<details") == before.count("</details>"), name  # in no fold
        after = step.split(html.escape(cloud_policy.ATTESTATION), 1)[1].split("AI key</", 1)[0]
        assert "<details" not in after, name
        ticks = re.findall(r"<input type='checkbox'(?: id='minor')? name='(\w+)' value='1'"
                           r"( checked)?( disabled)?", step)  # fmt: skip
        off = " disabled" if name == "an audit at work" else ""
        minor = " checked" if name == "here, marked" else ""
        assert ticks == [("csam", minor, off), ("allowed", "", off)], name
    # the statement is the examiner's own: it stands ticked only for the one who made it
    mine = opened(drawn(app, "model", chosen(allowed=True, by="Sam Ortiz")))
    assert "name='allowed' value='1' checked" in mine
    assert "Stated by Sam Ortiz" in in_view(mine)
    assert "Stated by Dana Reyes" in in_view(opened(drawn(app, "model", chosen(allowed=True))))


def test_every_other_step_says_who_stated_the_case_may_use_the_cloud_and_when(app: App):
    for step in ("files", "claims", "owners", "run"):
        said = in_view(beside(drawn(app, step, chosen(allowed=True))))
        assert re.search(r"Your statement on AI Stated by Dana Reyes, Dec 2[45], 2026", said), step
        assert "Read it in full, or change it, in step 2" in said, step
        said = in_view(beside(drawn(app, step, chosen(csam=True))))
        assert "This case stays on this computer You said it concerns sexual material" in said, step
        assert "The cloud is not offered." in said, step


# ---------------------------------------------------------------- one step at a time


def test_a_form_comes_back_to_the_step_it_stands_on(app: App):
    """The screen runs no scripts and the server never sees a fragment, so a form names its step,
    and the page draws that step open again. The case file's rows are drawn open the same way."""
    elsewhere = {"/audit/start": "/run", "/case/lock": "/cases"}
    for step in STEPS:
        page = drawn(app, step, chosen(protection="encrypted"))
        assert f"<section class='pg-setup' id='{step}'>" in page
        forms = re.findall(
            r'<form [^>]*action="([^"]+)".*?name="next" value="([^"]*)"', opened(page), re.S
        )
        assert forms or step == "files"
        for action, back in forms:
            here = elsewhere.get(action, f"/setup?open={step}")
            assert html.unescape(back).startswith(here), (step, action, back)
    for name, row_ in (("encryption", "encryption"), ("backup", "backup")):
        assert f"<details id='{row_}' open>" in get(app, "/setup", open=name)
        assert f"<details id='{row_}' open>" not in get(app, "/setup")


@pytest.mark.parametrize(
    ("kind", "step"), [("audit", "run"), ("propose", "claims"), ("model_check", "model")]
)
def test_a_page_that_reloads_itself_holds_no_fold_and_no_field(app: App, kind: str, step: str):
    """A reload would snap shut what the examiner opened and empty what is half typed. So the
    step a job works on shows its progress and nothing to open or fill in, the case file says
    when each thing can be done, and the other steps, which hold the rest, stand still."""
    page = drawn(app, "", having(job=at_work(kind)))
    main = page.split("<main", 1)[1]
    assert "<meta http-equiv='refresh' content='10;url=/setup'>" in page
    assert f"<section class='pg-setup' id='{step}'>" in page
    assert "<progress " in opened(page) or kind == "model_check"
    assert "<details" not in main.split("<section class='pg-setup'", 1)[1]
    assert not re.search(r"<(?:textarea|select)|<input type='(?:text|password|file|date)", main)
    file = _words(_case_file(page))
    assert "This case is not encrypted . Mabillon cannot recover a lost passphrase." in file
    assert PLAIN_KEPT in file
    when = {"audit": "the audit is done", "model_check": "the model is checked"}
    until = when.get(kind, "the AI is done")
    for what in ("encrypt the case", "back it up"):
        assert f"You can {what} when {until}." in file
    for other in STEPS:
        if other != step:
            still = drawn(app, other, having(job=at_work(kind)))
            assert "http-equiv='refresh'" not in still, other


def test_the_last_audits_verdicts_are_counted_and_green_only_where_earned(app: App):
    from ui.pages import _support_mark

    page = get(app, "/setup")
    claims = step_row(page, "claims")
    counts = {
        name: int(n.replace(",", ""))
        for n, name in re.findall(r"</span>([\d,]+) ([A-Z][a-z ]+)</span>", claims)
    }
    assert app.case is not None
    conn = connect(app.case.db)
    try:
        states = claim_states(conn)
    finally:
        conn.close()
    assert sum(counts.values()) == len(states) == 23
    said = Counter(s.decision.verdict.value for s in states if s.decision is not None)
    assert counts == {name.capitalize(): n for name, n in said.items()}
    # the Supported count carries the mark the Claims page would give it, and nothing else does
    mark = _support_mark(states)
    assert f"<span class='t-sup{mark}'>" in claims
    assert claims.count("sup-earned") + claims.count("sup-confirmed") <= 1
    rows = page.split("<ol class='k-steps su-rows'>", 1)[1].split("</ol>", 1)[0]
    assert "verified" not in _words(rows).lower()
    # a case never audited shows its five steps, with no verdict to count
    assert "class='su-tally'" in page
    assert "class='su-tally'" not in drawn(app, "", having(audited=False))


def test_set_up_and_run_run_no_scripts(app: App):
    for step in ("", *STEPS, "encryption", "backup"):
        assert "<script" not in get(app, "/setup", open=step)
    assert "<script" not in get(app, "/run")
