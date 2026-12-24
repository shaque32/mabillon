## 2026-12-24: App look: one font, one pill, flat cards, one column (#373)
- Changed: the four look fixes from the 2026-12-21 audit of the Case file look, screen only.
  (1) Titles, claim sentences and counts are IBM Plex Sans at weight 600; Instrument Serif is
  left to the Mabillon wordmark, and the digits-only "Serif Figures" face is gone, so a dated
  title is one font. The type scale drops its two serif headline sizes (five sizes, was seven).
  (2) Only a verdict is a pill, and only where it is the finding (a claim's card, a claim's
  head, a Timeline difference). Claim ids, counts, stance, tier, "this phone", "recommended",
  the hash chain's state and where the model runs are plain words with the same text and the
  same colors; in a list or a table a verdict is its mark and its word. (3) One card corner
  (8px; the 12px step is gone, the 18px step is the message bubble's), one shadow token kept
  for the menu and the toast, no shadow under cards, buttons or tabs, no ring or box around the
  claim page's verdict, no grey boxes or icon column in Set up's side panel. (4) Case overview,
  Cases, Audit progress and the Audit log's cards fill the page column (they stopped at 880px),
  and the top bar starts on the claim page's left edge. Also removed: the "23 claims" line over
  the Claims headline, the "Set up and run" label and progress dashes over Set up's headline
  (the step list now says "Steps: N of 5 done" to a screen reader), the sparkle icon on
  "Assumptions proposed by agent", and the number on an Already decided card that holds one
  decision. No word on any screen changed, and nothing under `core/` or in the report.
- Where: main (#373, merged 2026-12-24)
- Verified: tests/test_design_system.py (tokens updated; new test that only the wordmark is in
  the serif), the app page tests touched, ruff. Every main page of the scripted demo on
  synthetic case01 looked at in Chromium at 1440 and 390 px; the five screens of the approved
  preview match it. Safari and WebKit not run locally (Mac CI walk).
- Open: Safari look unverified until the Mac CI job runs. Provenance tiers still show on every
  item as words; ai_reviewed and counsel_reviewed stay the quiet default and never take the
  bold ink of confirmed.
- Affects: none (app look only)
- Status doc: no change
