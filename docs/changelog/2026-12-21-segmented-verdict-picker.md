## 2026-12-21: Verdict and flag pickers as segmented bars; dropdowns drawn like the app (#358)
- Changed: the claim page's "Your own verdict" override and the "It should be" pickers of
  Flag this verdict and Flag this label were native dropdowns (Safari draws them as its own
  pill). They are now one segmented bar of radios each. The override bar starts with nothing
  picked and the form will not send without a pick (the dropdown opened on Supported). Every
  other dropdown keeps its list but is drawn like the app's fields with the app's chevron; the
  open list stays the system's own, since the page runs no script. Field names and values are
  unchanged.
- Where: main (#358, merged 2026-12-21)
- Verified: tests/test_pickers.py (new), test_design_system, flags, review screen, identity,
  restore and setup page tests pass locally; Chromium screenshots at 1440 and 390 px. Safari
  not run locally (Mac CI walk).
- Open: Safari look unverified until the Mac CI job runs.
- Affects: none (app look; an override now needs an explicit pick)
- Status doc: no change
