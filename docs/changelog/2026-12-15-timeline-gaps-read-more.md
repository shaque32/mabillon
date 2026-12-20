## 2026-12-15: Screen: Gaps cards and the Timeline summary show one short line, the rest under Read more (#309)
- Changed: the last piece of the demo text trim (#292, #293), on top of #291's rows and cards.
  Screen only: no file under `core/` changes, so the saved report and `verify-bundle` are
  untouched and REPORT_VERSION stays 0.41.0. No wording is removed: what leaves the view is on
  the same page, in a native fold.
  - Gaps: a quiet stretch's card shows what is quiet, for how long, from when to when, and the
    limits: one short Searched line with the source's coverage (for a curated report: "a quiet
    stretch may only reflect the examiner's choice"; this short form is new wording, and the
    report's full line stays in the fold), and the series' records with no usable time, when it
    has any. The pace, the records on either side with their file rows, the report's full
    Searched line, other phones, the document's times and the exported values are in the
    card's Read more. Cards inside the threads fold, the strip with its caption, and each
    phone's note (tier, what a pace is, how to read the times) are unchanged.
  - Timeline: the 48-word summary is one line of counts, each status as its chip names it
    ("19 dates or times: Differs 1, Order differs 1, Matches 6, No record tied 11."); the
    summary is in a Read more under it. The page's note and the rows are unchanged. Folds on
    the rows, and on the notes about how to read the times, were built and dropped in review:
    they saved a line or two and hid why a row has its status or which zone a time is in.
  - `read_more()` takes `cited`: source text (an app or phone name, through `q()`) that ends
    a fold's screen-reader name. A card's fold is named by its series, its phone and its first
    time, which tells two cards' folds apart.
- Where: main (#309, merged 2026-12-15)
- Verified: `tests/test_read_more_timeline.py` (new, 10 tests) with the other tests on these
  pages, 166 passed in the cloud container (encryption tests need sqlcipher3 and run in CI). On
  the scripted demo at 1440 px, measured 2026-12-15, words a sighted reader sees: Gaps 3,713 px
  and 1,505 words before, 2,333 px and 628 words after; Timeline 3,414 px and 1,562 words
  before, 3,394 px and 1,531 words after. No audit code is touched; eval numbers from GitHub's
  `make check` go in the PR description.
- Open: the no-usable-time row in view is held by a unit test on a synthetic series and was not
  seen on a rendered page (the demo has no untimed record; unverified by eye). That row reads
  "1 record ... have" for a single record, as the report's own row does: fixing it means a
  report change (REPORT_VERSION bump, Arsh's go-ahead) and is not in this PR. Phone width was
  not checked by eye for these two pages.
- Affects: none (layout of two review screens and one new short coverage line; no capability,
  privacy, performance or claim changes).
- Status doc: no change
