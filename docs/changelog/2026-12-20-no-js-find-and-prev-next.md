## 2026-12-20: Find a claim, previous and next claim, back to the card, with no script (#344)
- Changed: Arsh chose on 2026-12-20 to keep the app script-free through pilot (CSP unchanged).
  The review screen gains plain-HTML ways around a case: a GET Find a claim form on `/claims`
  (`?q=`, every word must match a claim's name, id, place or wording; the groups keep only
  matches, a line says how many of all claims matched, the whole-case counts step aside, the
  headline still counts every claim); Previous / Next claim links at the end of a claim page
  (side ledger order); the evidence page's claim link lands on the item's card instead of the
  top of the claim page; the menu marks the open page with `aria-current=page`.
- Where: PR #344
- Verified: tests/test_no_js_navigation.py (7 tests); 321 UI tests across 12 files and
  tests/test_design_system.py pass locally (cloud container, 2026-12-20); checked in Chromium
  with JavaScript off on synthetic demo case01 at 1440 and 390 px.
- Open: Find matches words in the claim's own text, name, id and place only, not evidence or
  record text. A back link to a card inside a closed fold lands at the fold where the browser
  opens it (Chromium does; Safari unverified).
- Affects: capabilities (review screen navigation); no verdict, privacy, performance or
  customer-claim change.
- Status doc: pending: §8 item 3 (Expert review screen), after "The claims queue (`/claims`,
  #108) opens with how many claims need the expert and one count per group (#206)", add "; Find
  a claim (`?q=`) narrows the groups to claims whose name, id, place or wording holds every
  typed word, and a claim page links the previous and next claim (#344)".
