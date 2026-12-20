## 2026-12-20: App look "Case file", part 1 of 5: tokens v2, top bar, shared controls (#346)
- Changed: the first of five PRs of the "Case file" redesign Arsh approved from the mockups.
  Every page takes the new skin and keeps its layout and every word it showed; the later PRs
  restructure the claim page, the Claims list and Set up. Still no script and no image request
  (the CSP is unchanged), no new font file, no new dependency, nothing under `core/`.
  - Tokens v2 (`ui/theme.py`, `TOKENS_CSS`): a warm canvas (`--paper`) holding white surfaces
    (`--surface`), two quieter fills (`--well`, `--sunk`), a stronger hairline (`--line-strong`),
    an indigo accent (`--accent` #3336A6, with `--accent-press` and `--accent-line`),
    `--signal-line`, three shadow tokens, a radius scale (4, 8, 12, 18px and a pill) and `--top`
    (the bar's height). Eighteen colors in all. Two mockup values were darkened to hold WCAG AA
    (4.5:1) on every fill: `--support` #1E7B4F to #1C7249 (lowest 4.60, on `--quote`) and
    `--signal` #C4412B to #B43C28 (lowest 4.52, on `--quote`).
  - Type: the scale steps up (smallest 13px, text 15px) and gains `--t6` (40px) and `--t7`
    (60px). Page titles are set in Instrument Serif; their digits come from "Serif Figures", IBM
    Plex Sans cut to the ten digits at 86% (`@font-face` with `unicode-range`), because the
    serif's 1 reads as a lowercase L in a date or a count.
  - Chrome: the fixed left sidebar is replaced by one sticky top bar (`Page.wrap`, `_nav` in
    `ui/pages.py`): mark and name, the open case, Claims, Report, Set up and run, then every page
    of the case under "More" in the same groups as before, then where the model runs, the
    reviewer, Account when there is one, and Help. More is a `<details>` element, not the
    popover attribute (the Mac window's WebKit may not know it): it opens with no script and
    from the keyboard, and a click outside closes it. When the open page is in the menu only,
    More's button shows that page's name. At or under 1100px the three links fold into the same
    menu; under 820px the right-hand items move to a second row. "More" is the one new word.
  - Shared controls redrawn from the tokens: buttons, fields, checkboxes and radios, status
    pills, chips and badges, cards, folds, tables, notices, the toast, message bubbles (sender,
    direction and time as before), focus rings, selection. Verdict words stay ink; the color is
    in the pill's mark and tint. Green is still only for support an expert, counsel or the code
    checks stand behind.
  - `ui/icons.py`: `icon(name)` returns an inline SVG drawing that takes the text color. This PR
    uses two (the reviewer, More's chevron); the rest are there for the later PRs.
  - Per-page CSS (`ui/css/*.py`) changed only as far as the skin needs: units become cards,
    1px separators are borders, the claim page's verdict is a stamp, phone paddings.
  - `tests/test_design_system.py` rewritten for v2, with nothing loosened: the token block is
    the exact agreed set; no color literal outside it (rgba only inside the three shadow
    tokens); AA for every text color on every fill, the new surfaces included, and for white on
    every solid; green only where earned (logic unchanged); no gradient; `box-shadow` only from
    the shadow tokens; radii only from the radius scale (new); spacing and type only from their
    scales; a font size never without its line height (stricter: it now fails on a size set
    alone); every motion stops under reduced motion and the keyframes stay `toast-out` and
    `arrive`; icons are inline and take `currentColor` (new); no inline styles.
    `tests/test_top_bar.py` (new) pins the bar: every page under More, the three on the bar,
    `<details>` and no popover, the button naming the open page, the narrow-window fold.
  - Two tests changed with the chrome: `tests/test_ease_overview.py` pins the new rule for two
    stacked notices (both first lines still in view; the markup assertions are unchanged), and a
    comment in `tests/test_demo.py` no longer says "sidebar".
  - `docs/review-screen.md` gains "Look and navigation".
- Where: branch `claude/project-thread-btye3y`, PR #346
- Verified: `tests/test_design_system.py` (14 tests) and `tests/test_top_bar.py` (5 tests) pass;
  the whole suite, run once in the cloud
  container on 2026-12-20 without `tests/test_encryption.py`: 7,011 passed, 17 skipped, 1
  expected failure, 29 failed, none from this change: 22 need `sqlcipher3`, which the container
  lacks; 6 zone tests (`test_zone_same_clock.py`, one each in `test_leapp.py` and
  `test_validation_run.py`) fail the same way on main there; and
  `test_packaging.py::test_every_module_a_shipped_file_imports_is_shipped` failed only while
  `ui/icons.py` was not yet added to git, and passes since. `ruff check .` and
  `ruff format --check .` pass. `make eval`, same day and container: case01 model-free accuracy
  1.00 with 0 false supported (PASS), unreviewed 0.55 (report only); hostile PASS (0 of 5
  model-only and none of the 7 structural claims supported); case02 aggregate 0.90 with 0 false
  supported (report only). No number moved: nothing under `core/` or `eval/` changed. Looked at in headless
  Chromium in the cloud container on the synthetic demo case, 2026-12-20: 41 pages plus the
  open menu at 1440px and at 390px, before and after; no page scrolls sideways at either width;
  the visible text of every page is the same before and after apart from the bar (compared from
  the pages' text). Safari and the Mac window's WebKit: unverified.
- Open: the layouts are the old ones in the new skin until PRs 2 to 5: the Claims counts are
  plain numbers, Set up is still five tables and not the step rail, the claim page keeps its
  side ledger. The message a link jumps to rests on the accent wash, so its arrival highlight
  (#329) no longer visibly fades on that one element; rows, items and Timeline rows still fade.
  `--support` and `--signal` differ slightly from the mockup (above). Safari rendering of
  `size-adjust` on the digits face and of the `<details>` menu is unmeasured.
- Affects: none (a look and navigation change; no capability, privacy, performance or
  customer-facing claim changes)
- Status doc: pending: section 8 "Implemented features", in the item that describes the review
  screen, replace "The sidebar's links (#110, moved from top tabs by #167) come in three groups
  (review; tools to look closer; set-up and record), with Cases on the case card and Help in the
  sidebar's foot (#206)" with "A top bar (#346, replacing the sidebar of #167) holds Claims,
  Report and Set up and run; every page of the case is under its More menu (a `<details>`
  element, no script) in the same groups (review; tools to look closer; set-up and record; All
  cases), and Help ends the bar". In the merged-PR list at the end of section 8, add "app look
  Case file, part 1: tokens v2, top bar, shared controls (#346)".
