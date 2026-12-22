## 2026-12-22: Validation scorer reports v6's verdicts after a review (#363)
- Changed: validation scorer 1.8.0 (`eval/validation/score_hickman.py`, new
  `eval/validation/score_examiner.py`). With `--plan v6` the score also reports the verdicts after
  someone has reviewed them, as v6 plan amendment 2 words it (draft; Arsh has not signed it yet):
  - **Accept everything:** the rubber-stamp expert accepts every labeled item. It is a bound on
    the worst reviewer, never an accuracy. Identity links are left alone: re-deciding reads the
    stored checks and never the links, so confirming one cannot change these verdicts.
  - **A blind examiner on 30 claims:** `--examiner-case` reads the case an examiner reviewed and
    handed back. Claims are taken in a fixed hash order of their ids until 30 have an item to
    review; the claims passed on the way keep the run's verdict, and all of them are scored.
    `python -m eval.validation.score_examiner results.zip` prints the 30. A case that is not the
    scored run, reviewed, is refused: another build, a broken audit log or one that does not
    continue the run's, a decision the log does not hold, or a changed record, label, check or
    model call. An override is listed and never scored; so is an action outside the plan.
  - A run audited under other rules than the checkout's is refused with `--plan v6`.
  - Both are reported, never a bar. No bar, no measure and no other plan's score changes.
  - The validation driver (setup 8) prints no claim across two pages, and records
    `cut_paragraphs`, the claims whose stored paragraph the filler reads in part. On v5's claims
    there were two: one split between two sentences by a page break (fixed by the layout), and one
    whose last printed line is "EDT." after "3:03 p.m.", which the affidavit reader stores as a
    paragraph of its own.
- Where: PR #363
- Verified: `tests/test_validation_examiner.py` and `tests/test_validation_run.py` (synthetic
  data). On a free replay of the v5 two-phone run on main 18aea6c (stored answers, no model call,
  development data) the first-run verdicts, the key-guided review and the bars were the same under
  scorers 1.7.0 and 1.8.0. The app opened that run's published case and recorded an examiner's
  decisions with the network cut off; the number of stored model calls did not change, and the
  returned case scored. With the new layout, 0 of 2,400 random synthetic claims were split.
- Open: amendment 2 needs Arsh's signature; without it v6 does not use the examiner step. The
  affidavit reader still stores a short capitals line after "a.m." or "p.m." ("EDT.") as its own
  paragraph; that is a `core/ingest/govdoc.py` fix, not in this PR.
- Affects: none (evaluation only; no `core/` change)
- Status doc: pending: in the header's version list, change "validation scorer 1.7.0" to
  "validation scorer 1.8.0" and add "1.8.0 #363" to its version history.
