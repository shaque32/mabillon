"""The demo text trim on Set up and run (2026-12-09): each long paragraph shows one short line,
and its full wording sits in a "Read more" fold on the same page. Nothing is cut: each test holds
the whole earlier text to a fold, and the limits (an untested format, a report that cannot show
absence, an unencrypted backup, a lost passphrase) to the visible page."""

from __future__ import annotations

import html
import re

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


def test_the_estimate_shows_its_total_and_folds_how_it_was_worked_out(app: App):  # noqa: F811
    run = get(app, "/setup").split("<h2 id='run'>", 1)[1]
    shown = _shown(run)
    m = re.search(r"Rough estimate for 23 claims: ([^.(]+)\.", shown)
    assert m is not None
    assert "model calls per claim" not in shown and "not this computer" not in shown
    (full,) = [f for f in folds(run) if f.startswith("<p>Rough estimate")]
    assert f"Rough estimate for 23 claims: {m[1]} (about" in full
    assert "not this computer)." in full


def test_running_a_finished_audit_again_says_it_takes_hours_and_folds_the_rest(app: App):  # noqa: F811
    run = get(app, "/setup").split("<h2 id='run'>", 1)[1]
    shown = _shown(run)
    assert re.search(r"This case was audited on \S+\. A full run again takes hours\.", shown)
    assert "Re-run verdicts" not in shown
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


def test_unfinished_encryption_says_so_in_view(app: App):  # noqa: F811
    out = pages.encryption_section(app._page(), "partial", False)
    shown = _shown(out)
    assert "Encryption did not finish. Part of this case is still not encrypted." in shown
    assert "nothing is lost either way" not in shown
    assert (
        "Encryption did not finish. Part of this case is still not encrypted. Enter the "
        "passphrase chosen when it started (or the recovery key) to finish; nothing is lost "
        "either way." in folds(out)[0]
    )
    assert "Finish encrypting" in shown


def test_a_new_recovery_key_says_the_old_one_stops_working_in_view(app: App):  # noqa: F811
    out = pages.encryption_section(app._page(), "encrypted", False)
    shown = _shown(out)
    assert (
        "For a lost or never written down recovery key. The old one stops opening the case."
        in shown
    )
    assert (
        "For a lost or never written down recovery key. The new key is shown once at the top of "
        "this page; the old one stops opening the case." in folds(out)[0]
    )


def test_the_recovery_key_box_keeps_the_lost_passphrase_warning_in_view(app: App):  # noqa: F811
    out = pages.recovery_box(app._page(), "AAAA-BBBB")
    shown = _shown(out)
    assert (
        "Write down this case's recovery key now. It opens the case if the passphrase is lost. "
        "Mabillon keeps no copy anywhere." in shown
    )
    assert "AAAA-BBBB" in shown and "I have written it down" in shown
    assert (
        "Write down this case's recovery key now. It opens the case if the passphrase is lost. "
        "Mabillon keeps no copy anywhere: once you press the button below, it cannot be shown "
        "again. Keep it away from this computer (on paper, or in your password manager). Until "
        "then, this case cannot be locked." in folds(out)[0]
    )


def test_a_maybe_missing_recovery_key_keeps_its_warning_in_view(app: App):  # noqa: F811
    out = pages.recovery_box(app._page(), None, unconfirmed=True)
    shown = _shown(out)
    assert "This case may have no usable recovery key." in shown
    assert "Without it, a lost passphrase loses the case." in shown
    assert "Make a new recovery key" in shown
    assert (
        "This case may have no usable recovery key. One was made, but Mabillon stopped or the "
        "case was locked before anyone said it was written down. If you did not write it down, "
        "make a new one now: without it, a lost passphrase loses the case." in folds(out)[0]
    )


# ---------------------------------------------------------------- what stays as it was


def test_a_stipulation_is_still_not_a_finding_in_view(app: App):  # noqa: F811
    owners = get(app, "/setup").split("<h2 id='owners'>", 1)[1].split("<h2", 1)[0]
    assert "A stipulation you make, not a finding." in _shown(owners)


def test_set_up_and_run_run_no_scripts(app: App):  # noqa: F811
    for path in ("/setup", "/run"):
        assert "<script" not in get(app, path)
