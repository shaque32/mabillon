## 2026-12-15: Screen: Timeline and Gaps show one short line each, the rest under Read more (#309)
- Changed: the last piece of the demo text trim (#292, #293), on top of #291's rows and cards.
  Screen only: no file under `core/` changes, so the saved report and `verify-bundle` are
  untouched and REPORT_VERSION stays 0.41.0. Nothing is cut: every word the pages showed is
  still on the same page, in a native fold.
  - Gaps: a quiet stretch's card shows what is quiet, for how long, from when to when, and one
    short Searched line with the source's coverage (for a curated report: "a quiet stretch may
    only reflect the examiner's choice"). The pace (the report's own sentence, with its "a rate,
    not a count of missing records" caveat), either side, the report's full Searched line, other
    phones, the document's times and the exported values are in the card's Read more. The strip
    caption shows its first two parts and is whole in the phone's Read more. A card inside the
    threads fold shows everything unfolded, so no fold sits inside a fold.
  - Timeline: the 48-word summary is one counts line in the status words; the summary and how
    to read the times fold under Read more, and the tiers and the Excel row note stay in view.
    The rows are unchanged: a fold there was built and dropped in review, because a row is
    already short and the fold hid why a row has its status.
  - Stays in view: the not-found caveat, the tier line on both pages, what was searched and the
    source's coverage on every card, every record's file row and zoned time.
- Where: PR #309
- Verified: `tests/test_read_more_timeline.py` (new, 7 tests) with the nearest screen tests, 93
  passed in the cloud container (encryption tests need sqlcipher3 and run in CI). On the
  scripted demo at 1440 px, measured 2026-12-15: Gaps 3,713 px and 1,507 words in view before,
  2,325 px and 564 words after; Timeline 3,414 px and 1,564 words before, 3,398 px and 1,525
  words after. No audit code is touched; eval numbers from GitHub's `make check` go in the PR
  description.
- Open: phone width is held by the earlier tests and was not checked by eye for these two pages
  (unverified by eye).
- Affects: none (layout and wording of two review screens; no capability, privacy, performance
  or claim changes).
- Status doc: no change
