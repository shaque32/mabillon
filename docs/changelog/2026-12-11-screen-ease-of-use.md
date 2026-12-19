## 2026-12-11: Screen: 34 small ease-of-use fixes, one clear next step a page (#293)
- Changed: Arsh asked that the demo text trim (#292) also cover ease of use, not only words.
  Screen only: no file under `core/` changes, so the saved report and `verify-bundle` are
  untouched and REPORT_VERSION stays 0.41.0. Views are logged as before: the way back's `from`
  field is dropped before a view is recorded, so a view entry neither stores nor counts it.
  One fix per commit.
  - One clear next step: Case, Cases and a finished Run each have one solid button (Start
    reviewing, Open, Review the claims; Re-run verdicts while verdicts are out of date). Set
    up's To do lines and the step still to do are links. Propose claims names the case's model
    and, before a choice of where the AI runs, is disabled with a link to that step (the app
    already refused the click).
  - Coming back to where you were: saving your name keeps the page; a refused Add a claim
    returns to the refilled form (also when a running audit or claim proposal refused it), and
    the form asks for the name itself, keeping what was typed while the name is saved (a kept
    claim is shown only in the case it was typed in); Selection cards end with Back to the list, and a message's
    conversation page leads back to the card it was opened from (the `from` value is matched
    against the cards that mark the message and is never used as a link; without it the card
    that placed a quote on the message comes first; a message no card marks goes back to the
    page).
  - Less to scan: page-top notices share one hairline; Add a claim picks no paragraph for the
    expert, and claim id and type share a row; Selection opens with an On this page list and a
    key to the bubbles; the Audit log shows its entries before the Flags tool; Help opens with
    links to its four parts and its glossary uses the screen's own labels (it now defines
    Contradiction found and Not current); Exhibits shows Status only when an exhibit needs
    searching again; Request letter sits beside Report in the menu.
  - Phone width: the Run table, the exhibit match and conversation rows and the Activity trail
    stack instead of widening the page.
  - Report on screen: Back to the case and Save sit at both ends and neither prints. The saved
    file is the same bytes as before.
  - Dropped in review: an exhibit "left out" line (a new derived statement with no tier),
    phone-width CSS inside the report, a "some verdicts are not current" line on the on-screen
    report (it pointed to a re-run the case page does not always offer), and removing "not
    applicable" from the government document's file row (docs/METHODS.md describes it).
- Where: main (#293, merged 2026-12-15)
- Verified: `tests/test_ease_*.py` (new, 46 tests) with the nearest screen tests, 467 passed and 2 skipped
  in the cloud container (encryption tests need sqlcipher3 and run in CI). Checked by eye at
  1440 px on the scripted demo; the phone-width changes are held by tests and not checked by eye
  (unverified by eye). No audit code is touched; eval numbers from GitHub's `make check` go in
  the PR description.
- Open: bigger ease-of-use ideas are not built and wait for Arsh (a Next card on Set up with
  done steps collapsed, a phone-width menu, listing a claim once on Claims, Encryption and
  Backup under one Case settings fold). The scripted demo still shows step 4 as To do.
- Affects: none (layout, links and wording of the review screen; no capability, privacy,
  performance or claim changes).
- Status doc: no change
