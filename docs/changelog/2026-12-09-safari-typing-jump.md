## 2026-12-09: Claim page: typing a reason no longer scrolls the window up in Safari (#290)
- Changed: Arsh, 2026-12-09: on the claim page the window jumped up at the first key typed in a
  reason box. A claim opened from the side ledger lands on its ledger row (#lg-<id>), and while
  that row is the target ui/css/claim.py gave the page 100vh of scroll padding, to keep the
  window at the top of the new claim. Safari keeps a box being typed in inside the padded view,
  which leaves no room, so it scrolled the window up. The padding now holds only while no input,
  textarea, select, button or fold title has focus (so Tab from the reason box to Accept does
  not bring it back). A focused link keeps it, because Chrome focuses a ledger link on click.
- Where: main (#290, merged 2026-12-15)
- Verified: packaging/safari_scroll.py step 5 (new) on the macos-15 runner, Safari 27.2: before
  the fix, typing moved the window from 400 to 108 px (D03) and from 855 to 456 px (C16). With
  the fix (commit 7ff6a77, run 2026-12-09) it stayed at 400 and 855 px, and Accept with no reason
  left it at 855 px. The stricter probe on 76b99b4 (same runner, same day) also checks that the
  typed text reached the box, and step 6 loads a fresh page with an empty box: same positions,
  text in the box. tests/test_review_screen.py checks the rule. Tab onto a button or fold title
  is checked in Chromium only (padding auto); unverified in Safari.
- Open: the Mac app's own window (WebKit through pywebview) is not driven by the check; it uses
  the same engine, unverified there.
- Affects: none
- Status doc: no change
