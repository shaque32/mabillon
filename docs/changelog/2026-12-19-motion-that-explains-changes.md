## 2026-12-19: Motion that explains a change: arrival highlight, folds, changed verdicts, audit bar (#PRNUM)
- Changed: Arsh asked whether animation could help the app convey information; he approved four
  motions that each explain a change, and nothing decorative. Still no script (the CSP is
  unchanged), so all of it is CSS plus one server-side mark.
  - Arriving: the item a form acted on (`/claim?id=..#<item>`, `#verdict`, `#edit` and the
    other form anchors) and the record a link jumps to (the target row on Message in its
    conversation, a Timeline row) light up in the accent wash, which fades to their resting look
    in 1.6 s (`ui/theme.py`, `@keyframes arrive`). The claim page's side-ledger row is left out:
    it marks where you are, not what changed. Sections and headings stay still.
  - Changed verdicts: a verdict re-run (the "Re-run verdicts" button, or a confirmed
    contradiction, which re-runs at once) now compares each claim's shown status before and
    after (`ui/app.py` `_redecide`, `_shown_verdicts`). The next page marks those claims' rows
    on Claims and in the claim page's side ledger (`li.changed`, one page only; a folded
    Supported group holding one opens), and the toast names them ("Verdict changed on C01.").
    Claims whose expert decision lapsed are already named by the existing sentence.
  - Folds: a fold's content fades and slides 8 px into place as it opens; the chevron turns.
    Closing is instant. Uses `::details-content` (Chrome 131+, Safari 18.4+, Firefox 143+);
    older browsers open folds as before.
  - Audit progress: while an audit runs, a plain bar under "Running: N of M claims finished"
    shows the same count (`<progress class='run'>`, `ui/css/setup.py`). It moves when the page
    refreshes itself (every 5 or 10 s); nothing pretends to move between refreshes.
  - Under `prefers-reduced-motion: reduce` nothing moves: changed rows keep a still wash, folds
    just open. A new test (`test_every_motion_stops_under_reduced_motion`) fails if any
    animation or transition lacks its reduced-motion off switch, or if a new `@keyframes`
    appears.
  - `packaging/safari_scroll.py` step 7 reports, in the Mac CI job, whether Safari runs the fold
    transition and the arrival highlight (report only).
- Where: branch claude/project-thread-tnizvg
- Verified: new and updated tests (run page bar, changed-row mark shown once, reduced-motion
  rule); the design-system tests pass. Before/after clips recorded in headless Chromium 1243 in
  the cloud container on the synthetic demo case, 2026-12-19. The run-page clip is the real
  `run_page` rendered with a stand-in running job (the demo cannot start a live audit without a
  model). Safari: unverified until the Mac CI job's step 7 output is read.
- Open: Safari behavior of the fold transition on `::details-content` is unmeasured. Folds do
  not animate their height (Safari has no `interpolate-size`); the content appears at full
  height and fades in.
- Affects: capabilities (the screen marks and names claims whose verdict a re-run changed);
  no privacy, performance or customer-facing claim change.
- Status doc: pending: in "8. Implemented features", the paragraph ending "forms are bound to their case.",
  add after that sentence: "After a verdict re-run the next page marks the claims whose status
  changed and the notice names them; the item an action or link lands on is briefly
  highlighted, folds slide open, and Audit progress shows a bar while an audit runs; all
  motion stops under reduced motion (#PRNUM)."
