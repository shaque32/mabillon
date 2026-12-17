## 2026-12-09: Claim page: the reason under the verdict, each assumption once with its evidence (#306)
- Changed: Arsh, 2026-12-09: the single-claim page "has so much text". Screen only. The
  verdict's plain reasons (core/report/why.py) now show under the verdict instead of in a
  closed "Why" fold; a reason that only says a part is backed by the records or an expert
  (tier observed, derived or confirmed) folds under "How each part is shown", since the line for
  that part already says so; a part backed by the AI reviewer, counsel or an inference stays in
  view; the rules' own
  text stays under "Technical details". "What has to be true" now carries each assumption's
  evidence under its line, grouped by review state, so the assumption text is written once (the
  "Assumption:" lines over the evidence are gone); the records a failed check cites sit under
  the line it failed on (a check on no listed line keeps its records under Evidence). A review
  every decided item shares is said once above the lines when every such item sits under a
  line. A review names the expert as they entered their name ("Accepted by Dana: "agreed"", not
  "expert:Dana: agreed"); counsel's says "by counsel X, not an expert". Also, from the post-merge review of #280: "The messages around it (N)"
  counts the neighbours only, a repeated contact is called a contact (core's KIND_BY_PREFIX),
  and the sentence over a contradicted claim's cited records no longer says "that check" when
  several checks failed.
- Where: PR #306
- Verified: tests/test_screen_records.py (6 new tests), test_demo.py, test_review_screen.py,
  test_first_read_fixes.py, test_flags.py, test_withheld_rationale.py, test_why_lines.py,
  test_design_system.py, test_report_consistency.py pass locally; full `make check` in CI
  (unverified until the PR runs).
  Checked by eye on the synthetic demo at 1440 px (C09, C10, C13, C16, D03).
- Open: the report's review_label (core/report/html.py) still raises KeyError on an item whose
  latest review is counsel's; fixing it changes a report fragment (REPORT_VERSION bump, Arsh's
  go-ahead), so it is not in this PR. The screen now lists counsel-accepted items as "Accepted by
  counsel, awaiting your decision" (they fell under "Supporting, not reviewed"). The tier of an
  account or thread a failed check cites is still not shown (from #280's
  review; needs a decision on that tier). Undecided items keep their full card with the
  decision form in view, now under their line.
- Report 0.42.0 (Grok on #306): a "Why" line read the tier anywhere in its reason, so an
  assumption whose own words quote "covered at tier derived by" could name the records as the
  backing of a part the AI reviewer covered. core/report/why.py now reads the tier right after
  the assumption's quoted text, and the claim page folds a part only on its stored coverage
  tier. Output is unchanged for any assumption whose text does not quote those words (271 tests
  across the report, bundle and screens pass); verdicts and rules are untouched.
- Affects: the report (version 0.42.0, the fix above); otherwise screen layout and wording.
  Verdicts and the audit log are unchanged. As with every report bump, verify-bundle on a bundle
  exported with 0.41.0 fails its report check and names the commit to verify it with.
- Status doc: pending: Report version line: 0.42.0 on main (a Why line names the tier after the
  assumption's quoted text).
