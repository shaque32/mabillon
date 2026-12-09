"""The demo text trim on Set up and run (2026-12-09): each long paragraph shows one short line,
and its full wording sits in a "Read more" fold on the same page. Nothing is cut: each test holds
the whole earlier text to a fold, and the limits (an untested format, a report that cannot show
absence, an unencrypted backup, a lost passphrase) to the visible page."""

from __future__ import annotations

import html
import re
import types

from core.casework import jobs
from core.db import connect
from core.ingest import coverage as import_coverage
from core.ingest import tested
from core.report.html import COVERAGE, format_notice
from tests.test_read_more import app, folds, get  # noqa: F401
from ui import pages
from ui.app import App


def _files(page: str) -> str:
    return page.split("<table class='tidy files'>", 1)[1].split("</table>", 1)[0]


def _rows(page: str) -> list[str]:
    return re.findall(r"<tr>.*?</tr>", _files(page), re.S)[1:]  # after the header row


def _words(markup: str) -> str:
    """Text without tags, spaces collapsed."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _shown(markup: str) -> str:
    """The words in view before any fold is opened, without tags."""
    return _words(re.sub(r"<details\b.*?</details>", "", markup, flags=re.S))


# ---------------------------------------------------------------- files


def test_the_untested_short_line_is_the_notice_s_own_words():
    assert pages.UNTESTED_SHORT == "Untested export format. Check results against the source tool."
    assert pages.UNTESTED_SHORT.split(".")[0] in tested.NOT_TESTED
    assert tested.CHECK_STEP.strip() in pages.UNTESTED_SHORT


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
            assert pages.UNTESTED_SHORT in shown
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
        shown, folded = pages._import_coverage(None, "src:x")  # type: ignore[arg-type]
        assert s.headline in shown and folded == ""
    monkeypatch.setattr(import_coverage, "summary", lambda _c, _s: Summary(clean))
    assert pages._import_coverage(None, "src:x") == ("", f"<p>{clean}</p>")  # type: ignore[arg-type]


def test_the_records_note_stays_beside_the_count_when_its_headline_is_in_view(
    app: App,  # noqa: F811
    monkeypatch,
):
    """A note that explains why Records differs from the import headline folds only with that
    headline: where the headline shows (an unverified format, something to review), so does it."""
    monkeypatch.setattr(
        pages, "_import_coverage", lambda conn, sid: ("<p>Unverified format. Imported.</p>", "")
    )
    rows = [r for r in _rows(get(app, "/setup")) if "account rows kept as accounts" in r]
    assert len(rows) == 2
    for row in rows:
        assert "account rows kept as accounts" in _shown(row)
        assert "<span class='muted rec-note'>" in row


# ---------------------------------------------------------------- the model, run the audit


def test_not_checked_yet_shows_and_how_the_check_runs_folds(app: App):  # noqa: F811
    saved, app.model_check = app.model_check, lambda *a, **k: None  # any check: not run yet
    try:
        page = get(app, "/setup")
    finally:
        app.model_check = saved
    model = page.split("<h3>The local model</h3>", 1)[1].split("<h2 id='run'>", 1)[0]
    assert "Not checked yet." in _shown(model)
    assert "9 GB" not in _shown(model)
    assert any(
        "Not checked yet. The audit checks the model before it starts, or check it now (the "
        "first check reads the whole 9 GB file, a minute or two)." in f
        for f in folds(model)
    )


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


def test_backup_shows_one_line_and_keeps_the_unencrypted_warning_in_view(app: App):  # noqa: F811
    backup = get(app, "/setup").split("<h2 id='backup'>", 1)[1]
    shown = _shown(backup)
    assert f"Makes a new folder with a verified copy of this case. {PLAIN_KEPT}" in shown
    assert "drive kept off this computer" not in shown
    assert BACKUP_FULL.format(kept=PLAIN_KEPT) in folds(backup)[0]


def test_an_encrypted_backup_folds_its_reassurance_with_the_rest(app: App):  # noqa: F811
    out = pages.backup_section(app._page(), False, "backups", "encrypted")
    assert "Makes a new folder with a verified copy of this case." in _shown(out)
    assert SEALED_KEPT not in _shown(out)
    assert BACKUP_FULL.format(kept=SEALED_KEPT) in folds(out)[0]


def test_a_partly_encrypted_case_says_its_backup_is_not_all_encrypted(app: App):  # noqa: F811
    out = pages.backup_section(app._page(), False, "backups", "partial")
    partial = (
        "Encryption of this case did not finish, so part of its backup is not encrypted either."
    )
    assert partial in _shown(out)
    assert SEALED_KEPT not in out and BACKUP_FULL.format(kept=partial) in folds(out)[0]


def test_warnings_about_the_passphrase_and_the_recovery_key_are_never_folded(app: App):  # noqa: F811
    """A warning at the moment of acting stays whole and in view: no Read more inside it."""
    page = app._page()
    for out in (
        pages.recovery_box(page, "AAAA-BBBB"),
        pages.recovery_box(page, None, unconfirmed=True),
        pages.encryption_section(page, "partial", False),
    ):
        assert "<details class='readmore'>" not in out
    assert "it cannot be shown again" in _shown(pages.recovery_box(page, "AAAA-BBBB"))
    assert "nothing is lost either way" in _shown(pages.encryption_section(page, "partial", False))


# ---------------------------------------------------------------- what stays as it was


def test_a_stipulation_is_still_not_a_finding_in_view(app: App):  # noqa: F811
    owners = get(app, "/setup").split("<h2 id='owners'>", 1)[1].split("<h2", 1)[0]
    assert "A stipulation you make, not a finding." in _shown(owners)


def test_set_up_and_run_run_no_scripts(app: App):  # noqa: F811
    for path in ("/setup", "/run"):
        assert "<script" not in get(app, path)
