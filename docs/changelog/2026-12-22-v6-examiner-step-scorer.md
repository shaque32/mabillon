## 2026-12-22: Validation scorer reports v6's verdicts after a review (#PRNUM)
- Changed: validation scorer 1.8.0 (`eval/validation/score_hickman.py`, new
  `eval/validation/score_examiner.py`). With `--plan v6` the score also reports the verdicts after
  someone has reviewed them, as v6 plan amendment 2 words it (draft; Arsh has not signed it yet):
  - **Accept everything:** the rubber-stamp expert accepts every labeled item, once with no
    proposed identity link confirmed and once with every one confirmed (`rubber_stamp_review` gains
    `confirm_links`, off by default). It is a bound on the worst reviewer, never an accuracy.
  - **A blind examiner on 30 claims:** `--examiner-case` reads the case an examiner reviewed and
    handed back. The 30 come from the claim ids alone, by the amendment's hash order. A case that
    is not the scored run, reviewed, is refused: another build, an audit log that does not
    continue the run's, or a changed record, label, check or model call. An examiner's override is
    listed and never scored; so is a change outside the plan's review actions.
  - Both are reported, never a bar. No bar, no measure and no other plan's score changes.
  - The driver and the score no longer say the filler reads only the opening part of a claim
    printed across a page break: since #300 it reads the whole paragraph.
- Where: PR #PRNUM
- Verified: `tests/test_validation_examiner.py` (12 tests, synthetic data). On a free replay of the
  v5 two-phone run on main 18aea6c (stored answers, no model call, development data) the score's
  bars were the same under scorers 1.7.0 and 1.8.0. The app opened that run's published case and
  recorded an examiner's decisions with the network cut off; the number of stored model calls did
  not change, and the returned case scored.
- Open: amendment 2 needs Arsh's signature; without it v6 does not use this. The examiner can only
  accept or dismiss items the run labeled: on that replay 13 of the 30 sampled claims (57 of all
  150) had any, so the other claims cannot change after a review. Re-deciding does not re-run
  checks, so a link confirmed in the review changes only what the rules read.
- Affects: none (evaluation only; no `core/` change)
- Status doc: pending: in the header's version list, change "validation scorer 1.7.0" to
  "validation scorer 1.8.0" and add "1.8.0 #PRNUM" to its version history.
