## 2026-12-21: Screen: a shared part is said once under Already decided, and nine smaller text cuts (#359)
- Changed: Arsh asked for another pass at wordy screens after the Case file look. Screen only:
  no file under `core/` changes, so the saved report and `verify-bundle` are untouched and
  REPORT_VERSION does not move.
  - Claim page, Already decided: when every decided item on a claim was judged for the same
    part, its wording is said once under the heading ("All 12 judged for: ...") and not on each
    row. Claims whose decided items span two or more parts still name the part on every row, in
    full. Stance and tier sit under a row's wording, not beside it, so the wording has the
    row's width. Tier, source row and who decided each item stay on every row.
  - The absence box printed "Found Found none."; the bold label is now the check's own first
    word. The check's stored text is unchanged.
  - Shorter lines: the empty evidence viewer ("No evidence item to decide."), Set up's
    model step (the second "Not chosen yet" goes; the line still says claims and the audit
    wait on the choice), the backup row (its not-encrypted warning stays in view), the
    Identities next-step line (when code proposes a link stays in "How links work") and the
    link-yourself note. Two lines that restated a label beside them are dropped: "Each card's
    fold gives the values as exported." and "Set up lists it as added by the expert, not the
    model."
- Where: main (#359, merged 2026-12-21)
- Verified: the screen tests that quoted the old words hold the new rule
  (`tests/test_screen_records.py`, `tests/test_ease_selection.py`, `tests/test_ease_setup.py`,
  `tests/test_read_more_setup.py`, `tests/test_demo.py`). On the scripted demo at 1440 px in the
  cloud container, 2026-12-21: claim C03 went from 6354 px and 1316 words to 4854 px and 1044
  words. Checked by eye at 1440 px on C03 (one part) and C16 (three parts); phone width is
  unverified by eye. Eval numbers come from GitHub's `make check`, in the PR description.
- Open: the longer text that is left on claim pages comes from `core/` (verdict reasons, the
  absence box's Searched and Found paragraphs with raw stipulation ids) and is shared with the
  report, so cutting it needs a REPORT_VERSION bump and Arsh's go-ahead. A record's card with
  one row still shows a "1" beside it.
- Affects: none
- Status doc: no change
