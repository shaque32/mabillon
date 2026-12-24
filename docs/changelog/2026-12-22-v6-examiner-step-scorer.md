## 2026-12-22: Validation scorer reports v6's verdicts after a review (#367)
- Changed: validation scorer 1.8.0 (`eval/validation/score_hickman.py`, new
  `eval/validation/score_examiner.py`). With `--plan v6` the score also reports the verdicts after
  someone has reviewed them, as v6 plan amendment 2 words it (signed by Arsh on 2026-12-24):
  - **Accept everything:** the rubber-stamp expert accepts every labeled item. It shows the
    worst a reviewer who approves everything could do, never an accuracy, and it is not a ceiling
    on false Supported: one who accepts only the support could cause more. Identity links are left alone: re-deciding reads the
    stored checks and never the links, so confirming one cannot change these verdicts.
  - **A blind examiner on 30 claims:** `--examiner-case` reads the case an examiner reviewed and
    handed back. Claims are taken in a fixed hash order of their ids until 30 have an item to
    review; the claims passed on the way keep the run's verdict, and all of them are scored.
    `python -m eval.validation.score_examiner results.zip` prints the 30. A case that is not the
    scored run, reviewed, is refused: another build, a broken audit log or one that does not
    continue the run's, a decision the log does not hold, a new review that is not an expert's, or a changed record, label, check or
    model call. So is a run that used an agent's proposal (v6 has none), since a later confirm of
    it would move a verdict. The examiner's logged accepts and dismissals are entered again on a
    copy of the run's own case and the rules decide there, so nothing else in the returned file,
    such as a trigger or a view, can move a scored verdict. A journal file that comes back beside the case is scored with it and
    its hash is named too. An override or an action outside the plan is listed and never scored; the run's
    own stipulations are used even if the examiner changed one.
  - A run audited under other rules than the checkout's is refused with `--plan v6`.
  - Both are reported, never a bar. No bar, no measure and no other plan's score changes.
  - For a claim printed across a page break, the score now says whether the filler read it whole or
    in part, from the driver's `cut_paragraphs` (#363). Before, it said "opening part only" for all.
- Where: PR #367
- Verified: `tests/test_validation_examiner.py`, `tests/test_validation_score.py` and
  `tests/test_validation_run.py` (synthetic data). A local run on 2026-12-22 (Linux cloud
  container, 4 CPU cores, not in CI) replayed the v5 two-phone run on main 18aea6c for free
  (stored answers, no model call, development data): the first-run verdicts, the key-guided review
  and the bars were the same under scorers 1.7.0 and 1.8.0. The app opened that run's published
  case and recorded an examiner's decisions with the network cut off; the number of stored model
  calls did not change, and the returned case scored.
- Open: who the examiner is, and their answer on whether they know the data set.
- Affects: none (evaluation only; no `core/` change)
- Status doc: pending: in the header's version list, change "validation scorer 1.7.0" to
  "validation scorer 1.8.0" and add "1.8.0 #367" to its version history; under "Later plans and tooling", change
  "scorer 1.7.0 (header)" to "scorer 1.8.0 (header)".
