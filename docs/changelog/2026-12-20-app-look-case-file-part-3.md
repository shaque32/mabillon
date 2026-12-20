## 2026-12-20: App look "Case file", part 3: every other page (#350)
- Changed: every page besides the claim page, the Claims list and Set up (part 2) now uses the
  same "Case file" system: a serif page headline, blocks that are one unit on white cards,
  status as pills with an icon, quiet metadata and one spacing scale. No page says anything
  new and nothing was reworded; same routes, same forms (action URLs, field names, values),
  same stored values; nothing under `core/`, `eval/` or `ui/app.py` changed; still no script
  and no image request (the CSP is unchanged).
  - Shared (`ui/theme.py`): the icon verdict pill (was scoped to the Claims list in
    `ui/css/claims.py`) and the `todo`/`plain` chips (were in `ui/css/setup.py`) moved here,
    so every page draws them the same way; new shared pieces: `.sheet` (a form or block as a
    white card), `h2 .count`, `p.back` (the link up, with an arrow), and the space between a
    page's notices and its headline. Green stays only on an earned Supported
    (`.verdict:has(> svg.i).v-earned`). The three part 2 pages render pixel-identical to
    before the move (compared at 1440 and 390 px).
  - Cases (`cases_page`, `ui/css/cases.py`): the name form and "new case" form are cards; the
    encryption cell carries a padlock (closed for locked or encrypted, open for plain). Error,
    "no case" and stored-verdict pages are one centred card.
  - Case page (`ui/css/overview.py`): the status block is a card with the one solid button;
    the verdict counts are serif figures over their names (same links, same marks).
  - Add a claim: the form is a card (`box sheet`).
  - Identities (`ui/identity_pages.py`, `ui/css/identities.py`): a link's state is a pill with
    an icon (dashed ring proposed, question mark unresolved, tick-ring confirmed by the expert,
    x-ring rejected) beside its tier badge; "Link an account yourself" is a card.
  - Exhibits, exhibit, match, request letter (`ui/restore_pages.py`, `ui/css/exhibits.py`):
    back links carry the arrow, the add-exhibit form is a card, the letter's download button
    has the download arrow, page widths match the other pages.
  - Selection audit and message context (`ui/selection_pages.py`): the back links carry the
    arrow; otherwise only the shared head spacing.
  - Timeline and Gaps (`ui/timeline_rows.py`, `ui/css/timeline.py`): each row's status is a
    pill with a mark (x-ring for a flagged row, the code mark for "Matches", a dashed ring
    otherwise; the words are the report's, unchanged), the stated text is the row's headline,
    a gap's "Searched" lines sit in a band inside its card. Nothing more is folded: coverage,
    untimed records, zone names, the pace caveat and the "Searched" lines stay in view.
  - Log (`log_page`, `ui/css/log.py`): "Hash chain verified" and the chain's facts are one
    card, the line a pill with a tick-ring in ink (a verified chain is not a finding, so not
    green); the view switch is a segmented control; the flag form is a card.
  - Activity (`ui/css/activity.py`): quieter trail bar. Run (`run_page`, `ui/css/setup.py`):
    each finished claim's verdict is the shared icon pill; page width as Set up. Help and
    Account (`ui/css/help.py`): sections are cards, the on-page links are pills.
  - Phone (390 px): no page scrolls sideways, also with every fold open on Timeline and Gaps
    (the settings fold used to push the page to 480 px).
- Where: branch claude/project-thread-btye3y (PR #350)
- Verified: 2026-12-20, cloud container (Linux, Python 3.12). `ruff check .` and
  `ruff format --check .` pass. Whole suite without `tests/test_encryption.py`, run once:
  7,113 passed, 17 skipped, 1 expected failure, 31 failed: the container's 28 (22 need
  `sqlcipher3`; 6 `Asia/Calcutta` zone tests in `test_zone_same_clock.py`, `test_leapp.py`,
  `test_validation_run.py`) and 3 tests that pinned old markup. Those 3 were moved to the new
  markup with their checks kept (`tests/test_ease_selection.py`: the back link's exact text
  and target, now with its arrow, and the match page's two equal ways back;
  `tests/test_screen_timeline.py`: a row's status is still the report's chip, compared with
  the added mark taken out) and pass; the 60 test files that render the screen were then run
  again: 1,551 passed, 10 skipped, 22 failed (the `sqlcipher3` ones). New
  `tests/test_case_file_other_pages.py` (11 tests): the shared pill and chips and green only
  through `v-earned`; Run's pills; Timeline's chips and their marks; Timeline's and Gaps'
  limits in view outside every fold; the Log's chain card not green; the forms on cards keep
  their action and fields; back links; the case list's padlocks; the Account page in three
  states; error pages; the phone overflow rules. Looked at in headless Chromium on the
  scripted demo (synthetic case01, no model, no network): every page at 1440 and 390 px
  before and after, Timeline and Gaps with every fold open, Identities with two proposed
  links, exhibit match and message context; Account (three states), the error pages and the
  case list with several, locked and no cases were rendered straight to files and looked at
  the same way. `make eval` not run (nothing under `core/` or `eval/` changed), so no eval
  numbers are reported. Safari and the Mac window's WebKit: unverified.
- Open: Safari/WebKit unverified (`:has()` carries the icon pill and the notice spacing). The
  Selection audit and the evidence item page changed least (back link, shared spacing); their
  cards were already in the system. The case page's verdict counts keep ring marks, not the
  pill's icons. The Account page and a locked or encrypted case's row were not seen in a live
  demo (no license server, no `sqlcipher3` here), only as rendered files and in tests. The
  sign-in "done" tab (`ui/account_page.py`) keeps its own small stylesheet. The report page
  (`core/report/`) is untouched.
- Affects: none (layout of the remaining screens; no capability, model, verdict path,
  privacy, network or performance change, and no new customer-facing claim)
- Status doc: no change
