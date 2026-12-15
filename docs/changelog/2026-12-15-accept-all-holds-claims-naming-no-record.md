## 2026-12-15: "Accept all" leaves claims that name no record for one-by-one decisions (#301)
- Changed: a proposed communication or timing claim with no quote, clock time, telephone number,
  account or file name of its own (`core/claims/guard.py` 1.0.0) is no longer accepted by "Accept
  all" (`ui/app.py` `_accept_all`). It stays proposed, and the message names it: "N left for you
  to decide one by one: ... Each has no quote, clock time, telephone number, account or file name
  of its own to say which record it means. Accept it as written, edit it, or remove it." Accepted
  one by one it is stored exactly as proposed. Counts, other claim types and claims the expert
  writes are never held. Why: the claim extraction check (#298) found 24-27% of Opus proposals
  name their record only by a pointer such as "the text", which read alone may not say which
  record it means, and these are types code checks alone may mark Supported. This is a sorting
  aid: it reads text only and changes no claim, type, verdict rule or check.
  The Claims table on Set up now folds each proposed claim's paragraph under its text
  ("Paragraph as printed (page X, paragraph Y)", the claim page's own text and place, via
  `core/review/status._where`): closed by default, open for a claim Accept all leaves out.
  Why: the extraction check's X6 run found claims right for their own words but narrower than
  their paragraph (a case03 claim drops who wrote a message, another drops what it meant), and
  the acceptance screen showed only the claim's text and "p. X, para Y". Not asked for by Arsh;
  it comes from that finding.
- Where: PR #301
- Verified: tests/test_claim_guard.py; tests/test_start_case.py (Accept all leaves a held claim,
  the message, one-by-one accept stores it unchanged; the Claims table folds each proposed
  claim's paragraph, open when held, with the same text and place as the claim page, and no
  fold once accepted). Development numbers (the guard was shaped
  on these; not a measure): held 17 of 20 vague communication and 47 of 60 vague timing
  proposals; would hold 0 of 45 gold communication and 6 of 38 gold timing claims (case01, 03-06,
  two fresh documents). On the stored Opus runs it holds 5-6 of 54-55 case01 proposals and
  10-32 per case on case03-06 (about 1 in 4 proposals).
- Open: measured once on the sealed re-measure set (bars G1, G2 in the plan). Whether a held
  claim can still be wrongly marked Supported is the X6 question, for the filler, checks and
  rules, not this guard. A scripted walk that clicks Accept all on case01 now meets held claims.
- Affects: the claim review screen's "Accept all" (more clicks for about 1 in 4 proposals today)
  and its Claims table (a paragraph fold under each proposed claim);
  no verdict path, model job, privacy or network change.
- Status doc: pending: section 7, under claim proposal, add: "'Accept all' leaves communication
  and timing proposals with no quote, clock time, telephone number, account or file name for
  one-by-one decisions (core/claims/guard.py), and the Claims table shows each proposed
  claim's paragraph in a fold, open for those claims."
