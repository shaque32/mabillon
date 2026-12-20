## 2026-12-20: A quote longer than the rows' words holds the claim (filler 22) (#354)
- Changed: A check finds a row's quoted words inside a longer message, so the words a claim
  quoted beyond a row's `quoted_text` were never read: 'DIAZ texted ORLOV "same. bring them
  thurs with the cash"' was code-SUPPORTED on synthetic case03 with a sender row and a message
  time row that both read only "same. bring them thurs" (Claude duet on #312, verified on main
  dea1dae). Filler 22 reads every quoted span of every claim (`_quote_left_unread`), whatever
  rows the claim has (claim-wide on the overseer's ask: a claim with a call's time row and no
  quote row, 'ORLOV and DIAZ spoke by phone at about 11:40 p.m. on March 9, 2026, "his call"',
  was also SUPPORTED on main): once each row's words are blanked (case-folded), anything left but
  whitespace, the claim's own `. , ; : ! ?` or a lone dash or apostrophe is "a quoted phrase no
  row reads", a core event only an expert carries, so the claim stays Unproven. It fails
  closed: a word, a digit, an emoji, "$", an arrow, a guillemet or an ellipsis holds it, and so
  does a span no row reads at all. Only one occurrence of one row's words is read in a span: a
  message holds them once, so a quote writing them twice or three times, or joining two rows'
  words, holds the claim (overseer probe on #354). A party's name in quotes (`_quote_is_a_party`) is no
  message and is skipped, as the two-quote rule skips it.
- Where: branch claude/project-thread-m7dgpb off main 4bc46b5, PR #354
- Verified: tests/test_quote_read_whole.py (32; the nine longer quotes and the two call quotes
  fail on main). Free replay of 663 claims (a13, iOS 15, v5, X6) vs main 2063484: 0 verdict
  moves, 0 false, one row-only move (a13 D096, gold contradicted, stays Unproven with a
  check_unsettled time row, now with a core event); no replay claim was wrong on main through
  this path. Lint, changelog check and make eval as on main (case01 gated 1.00, case02 0.90, case01 report-only 0.55);
  full tests 7,264 pass, and the 40 that fail are the same 40 that fail on main in this
  container (sqlcipher encryption, two zone names for one clock).
- Open: The rows' words are matched as written (case-folded, spaces made single): a quote the
  claim writes with other spaces or marks than the row (a curly apostrophe for a straight one)
  holds, the safe side. #312's per-span read beside call rows reads the same way and lands
  separately; whichever lands second shares `_quote_left_unread`.
- Affects: capabilities (a communication, timing or count claim quoting anything its rows do
  not read in full stays Unproven); customer-facing claims none.
- Status doc: pending: In the "5. Assumptions" row, after "(filler 20, schema 0.10.0, #289)",
  add: ". Every quoted span of a claim is read whole: words, digits or symbols no row's quoted
  words cover keep a core event (filler 22, #354)"; in the header
  line, "assumption filler 20 (21 since #311, re-read at `2063484`)" gains "; 22 since #354"; in
  the assumption filler line, "assumption filler 21" becomes "assumption filler 22".
