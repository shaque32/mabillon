## 2026-12-15: Screen: Timeline and Gaps show one short line each, the rest under Read more (#309)
- Changed: the last piece of the demo text trim (#292, #293), on top of #291's rows and cards.
  Screen only: no file under `core/` changes, so the saved report and `verify-bundle` are
  untouched and REPORT_VERSION stays 0.41.0. No wording is removed or changed: what leaves the
  view is on the same page, in a native fold.
  - Gaps: a quiet stretch's card shows what is quiet, for how long, from when to when, and the
    limits: one short Searched line with the source's coverage (for a curated report: "a quiet
    stretch may only reflect the examiner's choice"; this short form is new wording, and the
    report's full line stays in the fold), and the series' records with no usable time, when it
    has any. The pace, the records on either side with their file rows, the report's full
    Searched line, other phones, the document's times and the exported values are in the
    card's Read more. Cards inside the threads fold are drawn as before.
  - Gaps, once per phone: the tier and what a pace is stay in view under the strip, whose
    caption is unchanged; how to read the times and Excel rows is in a Read more.
  - Timeline: the 48-word summary is one counts line in the status words; the summary and how
    to read the times fold under Read more, and the tiers and the Excel row note stay in view.
    The rows are unchanged: a fold there was built and dropped in review, because a row is
    already short and the fold hid why a row has its status.
  - On both pages the note on how to read the times folds only when every time shown reads in
    one known zone; with two zones, or a phone that states none, it stays in view.
- Where: PR #309
- Verified: `tests/test_read_more_timeline.py` (new, 10 tests) with the nearest screen tests, 72
  passed in the cloud container (encryption tests need sqlcipher3 and run in CI). On the
  scripted demo at 1440 px, measured 2026-12-15, words a sighted reader sees: Gaps 3,713 px
  and 1,505 words before, 2,357 px and 574 words after; Timeline 3,414 px and 1,562 words
  before, 3,398 px and 1,516 words after. No audit code is touched; eval numbers from GitHub's
  `make check` go in the PR description.
- Open: the two-zone and no-zone notes and the no-usable-time row are held by unit tests on
  synthetic records and were not seen on a rendered page (the demo has one zone and no untimed
  record; unverified by eye). Phone width was not checked by eye for these two pages.
- Affects: none (layout of two review screens and one new short coverage line; no capability,
  privacy, performance or claim changes).
- Status doc: no change
