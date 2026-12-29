## 2026-12-25: a claim's number answers to what the expert says about its records (rules 0.11.0)
- Changed: a claim that states a number could be Supported on one accepted record, whatever the
  expert said about the others. On case01, "recorded 13 Telegram messages" read Supported,
  confirmed by an expert, after one record was accepted and the other 18 dismissed. Two rules:
  - Rule 3g. When an expert dismisses a record the count check counted, the count is read again on
    the records that are left. "Exactly 13" no longer stands, "at least 10" stands while 10 are
    left, and a count that needs a message from each side stands while one from each side is left.
    A count that failed on too many records no longer contradicts the claim once the extra ones
    are dismissed; the claim is then Unproven, never Supported. The reason names the records.
    Dismissing a nearby record that was never counted changes nothing.
  - Rule 2d. When the count check did not pass, accepted records carry the number only when they
    make it, not one of them alone. "Exchanged messages" with no number stays as rule 3e' has it.
  - A claim contradicted by its count alone is now labeled, so its records can be reviewed. That is
    up to 20 more model calls for each assumption of such a claim.
  - When such a claim's items to review do not show every record that was counted, the claim page
    lists the counted records under the verdict. The page gives a failed count as the reason only
    when the verdict rests on it, not when rule 3g set it aside or an expert overrode the verdict.
  - On a count, the review hint says: accept a record that is one of those counted, dismiss one
    that is not.
  - A scoped bundle always ships a dismissed record that a claim's count includes, because the
    verdict rests on it. The report (0.51.0) says which records are at issue.
- Where: branch (not merged)
- Verified: tests/test_rules_count_number.py (every review of one to four records, for "exactly",
  "at least" and "at most" 0 to 5, on a count that passed, failed or stayed open; case01 and case04
  from the examiner's decision to the report and to a bundle that verifies). 30,000 random phone
  logs: the rule against the count check run again without the dismissed records. In 32 it keeps an
  answer the recount leaves open, all from the first limit below; in 26 it is stricter (Unproven). Replay of the 181 signed and 663 development claims with a
  stand-in labeler and nine kinds of examiner: no verdict moves to Supported or Contradicted, and
  no claim without a stated number moves. make eval: gated bars unchanged.
- Open: a message that was not counted but repeats a counted one's words within 2 seconds is not
  read again. A record the count includes but the claim page never shows can't be accepted or
  dismissed, so one true claim of the 663 waits for an expert's override. How a real model labels
  the records of a wrong count is unverified (no model was run).
  Known limit (CodeRabbit on #391), kept as signed: the rules' own history says 0.11.0 never turns
  an Unproven into a Supported, and in one corner it does. An expert or counsel accepted a record
  the count does not name, every check passed, and the model left an open "complicates" label on the
  time. The claim is then Supported by the checks, the verdict it gets with nobody reviewing (30 of
  28,800 review choices tried). The next rules version is to correct it.
- Affects: capabilities (a verdict path), performance (a few more model calls)
- Status doc: pending: rules 0.11.0 with rules 2d and 3g; report 0.51.0; a claim whose only failed
  core check is its count is sent to the stance model
