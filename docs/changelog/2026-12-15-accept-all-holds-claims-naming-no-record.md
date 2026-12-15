## 2026-12-15: "Accept all" leaves claims that name no record for one-by-one decisions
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
- Where: branch local/claim-guard (PR to follow)
- Verified: tests/test_claim_guard.py; tests/test_start_case.py (Accept all leaves a held claim,
  the message, one-by-one accept stores it unchanged). Development numbers (the guard was shaped
  on these; not a measure): held 17 of 20 vague communication and 47 of 60 vague timing
  proposals; would hold 0 of 45 gold communication and 6 of 38 gold timing claims (case01, 03-06,
  two fresh documents). On the stored Opus runs it holds 5-6 of 54-55 case01 proposals and
  10-32 per case on case03-06 (about 1 in 4 proposals).
- Open: measured once on the sealed re-measure set (bars G1, G2 in the plan). Whether a held
  claim can still be wrongly marked Supported is the X6 question, for the filler, checks and
  rules, not this guard. A scripted walk that clicks Accept all on case01 now meets held claims.
- Affects: the claim review screen's "Accept all" (more clicks for about 1 in 4 proposals today);
  no verdict path, model job, privacy or network change.
- Status doc: pending: section 7, under claim proposal, add: "'Accept all' leaves communication
  and timing proposals with no quote, clock time, telephone number, account or file name for
  one-by-one decisions (core/claims/guard.py)."
