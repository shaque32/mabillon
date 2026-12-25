## 2026-12-25: Validation scorer prints v6's readiness marks (#390)
- Changed: with `--plan v6` the scorer (1.9.0, `eval/validation/score_examiner.py`) prints three marks
  beside the bars, from plan amendment 7. They answer "is this build ready for a supervised pilot".
  - M1: a reviewer accepts every labeled item. At most 1 claim may end up wrongly Supported or
    Contradicted, and each is named.
  - M2: the same, for a reviewer who accepts the supporting items and dismisses every other one,
    the app's doubts included.
  - M3: a reviewer who knows the key gets at least 70% of the answerable claims right, with the lower end
    of its 95% interval at least 60%. This is a ceiling, never an accuracy.
  - A careless reviewer (5% and 10% of decisions wrong, three fixed seeds each) is shown and is no mark.
  - No bar changes, and no other plan's score changes.
- Where: PR #390; it waits for Arsh's signature on amendment 7
- Verified: `tests/test_validation_examiner.py` (synthetic data) and the scorer's other tests, 255 passed.
  Scored on the stored practice run of v5's two phones (development data, build `906655e`, 2026-12-24, no
  model call): M1 4 of 150 wrong, M2 8 of 150, M3 25 of 99, so all three fail there. Every other line of
  that score is the same as scorer 1.8.0's.
- Open: marks M4 to M6 and the claim search's parts are not scored yet. They wait for the search's
  accept path.
- Affects: none (evaluation only; no `core/` change)
- Status doc: pending: in the versions line and the scorer line, "validation scorer 1.8.0" becomes
  "1.9.0, readiness marks M1 to M3 beside v6's bars"
