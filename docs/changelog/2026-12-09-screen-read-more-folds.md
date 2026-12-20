## 2026-12-09: Screen: long explanations show one short line and fold under "Read more" (#292)
- Changed: Arsh asked for the demo's long paragraphs to show one short line with the rest behind
  "Read more" (plan: `baker/plans/demo-text-trim.md` in the project files). Screen only: no file
  under `core/` changes, so the report, the audit log and `verify-bundle` are untouched and
  REPORT_VERSION stays 0.41.0. A shared `read_more()` in `ui/pages.py` draws one short line and a
  native fold (the screen runs no scripts) that holds the whole earlier wording.
  - Set up and run: the Fast explanation shows its own first sentence, word for word ("With
    Fast, Mabillon sends one question at a time to Anthropic."); the whole approved paragraph
    is in the fold. "Never leave this computer" is not shown without the list of what is sent
    beside it. The consent box, which says excerpts of the evidence are sent, and the stay-local
    box are unchanged and never folded. A
    phone file's row shows "Untested export format. Check results against the source tool." and
    "cannot show absence"; the full notice, a clean import's headline and the records note are
    in the row's fold (a headline with something to review, an import that read no rows and
    "N rows not stored as records" stay in view). The local model note, the time estimate (with
    "not measured on this computer"), the run-again note (which points to Re-run verdicts) and
    Backup each show one line. While a job runs and the page reloads itself, the folds are drawn
    open, without a short line the open text repeats. A records note folds only where its import
    headline folds.
  - Two older wordings on Set up are corrected, found in review: a Fast case's estimate named
    the local model's timing source for the cloud rate (it now says "measured in a test run on
    the cloud model; not this computer"), and a partly encrypted case's Backup said the backup
    stays encrypted (it now says in view that part of the backup is not encrypted either).
  - Selection: the opening shows "Code places every quote and counts every message; no model is
    involved. Nothing here changes a claim's verdict." over one fold with the whole opening and
    the definitions; the paired check shows "Not yet checked on real Cellebrite or AXIOM exports:
    synthetic data only." over its paragraph; the coverage notice's fold title now carries its
    limit ("the counts cover what was supplied").
  - Audit log: the intro and the Flags intro show their first sentences ("Flags never change a
    verdict." stays in view). Activity: the intro is one line, and the report switch itself says
    "Once included, anyone who reads the report sees it."
  - Each fold names what it holds for a screen reader ("Read more: about the backup").
    Identities: a missing `</p>` in "How links work" is closed.
  - Left whole on purpose: passphrase and recovery key warnings, the unfinished-audit banner,
    the withheld-rationale card, error messages, Help, the
    request letter, the single-claim and evidence pages (another thread), Timeline and Gaps (a
    follow-up PR on top of #291).
- Where: main (#292, merged 2026-12-11)
- Verified: `tests/test_read_more*.py` (new, 29 tests) hold each full text to its fold and each
  limit to the visible page; design system, cloud, demo, first-read, selection, activity and
  start-case tests pass locally (encryption tests need sqlcipher3 and run in CI). Checked by eye
  at 1440 and 390 px on the scripted demo. No audit code is touched; the eval numbers from
  GitHub's `make check` are in the PR description.
- Open: the single-claim page and the Set up claims table are other threads' work; an
  ease-of-use pass per page follows in this thread.
- Affects: none (wording and layout of the review screen only; no capability, privacy or claim
  changes; the privacy text is unchanged and stays on the page).
- Status doc: no change
