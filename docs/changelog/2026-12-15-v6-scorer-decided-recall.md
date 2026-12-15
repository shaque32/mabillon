## 2026-12-15: Scorer 1.7.0 (decided recall, v6 bars) and the pilot closed-case protocol (#294)
- Changed: v5's verdict accuracy (61 of 150, 41%) counts 51 gold-unproven claims that a run
  deciding nothing also gets right (34%); of the 99 claims the records settle, v5 pass 1
  decided 10 (10%). The validation card now prints decided recall (gold supported or
  contradicted, predicted the same; also per claim type) and the always-Unproven baseline beside
  accuracy. `score_hickman.py --plan v5|v6` prints that plan's bars: bar 4 in decision A's
  wording only (v5's score printed v4's beside it), and for v6 bar 10, decided recall with a
  Wilson 95% lower bound above 10% over a key with at least 30 Supported and 30 Contradicted
  (Arsh's card, 2026-12-15). `--plan v4` stays the default and every earlier output is
  unchanged. Adds `docs/validation/PILOT_CLOSED_CASE.md` (draft for Arsh): examiner answers sealed
  by SHA-256 before the run, every claim in the document scored, unreviewed verdicts compared,
  stop on any confirmed false Supported or Contradicted, only tallies leave the examiner's
  computer; and its answer-sheet template. Eval tooling and docs only: no file under `core/`.
- Where: PR #294
- Verified: tests/test_validation_card.py, tests/test_validation_score.py and
  tests/test_score_leapp.py pass locally (153 tests); new tests cover decided recall, the
  baseline, bar 4's wording under v5 and v6, bar 10 at its edge (16 of 100 passes, 15 of 100
  fails, v5's own 10 of 99 fails, a key short of 30 Supported fails) and an unknown plan refused
  before anything is written. Not run on any v6 data (none exists yet).
- Open: the v6 pre-registration is a draft awaiting Arsh's signature; the closed-case protocol
  has not been run with any examiner.
- Affects: none (validation measurement and pilot procedure; no capability, privacy or
  customer-facing claim changes; no number is newly quotable)
- Status doc: pending: header's versions line, replace "validation scorer 1.3.0
  (`eval/validation/score_hickman.py`, #165)" with "validation scorer 1.7.0
  (`eval/validation/score_hickman.py`; decided recall and the always-Unproven baseline on the
  card, `--plan v5|v6` bars; #294)"; section 11 (Pilot readiness), beside the onboarding and
  feedback form docs, add "closed-case comparison protocol (`docs/validation/PILOT_CLOSED_CASE.md`,
  draft, not yet run with an examiner)".
