## 2026-12-15: Scorer 1.7.0 (decided recall, v6 bars), driver paragraph mapping, pilot closed-case protocol (#294)
- Changed: v5's verdict accuracy (61 of 150, 41%, R1, pass 1; scored 2026-12-05 in the cloud
  workspace, `baker/validation/v5/runs/score/pass1/score.md` in the project files) counts 51
  gold-unproven claims that a run deciding nothing also gets right (34%); of the 99 claims the
  records settle, that pass decided 10 (missed support 36 of 37, missed contradiction 53 of 62). The validation card now prints decided recall (gold supported or
  contradicted, predicted the same; also per claim type) and the always-Unproven baseline beside
  accuracy. `score_hickman.py --plan v5|v6` prints that plan's bars under one `bars` key: bar 4
  in decision A's wording only (v5's score printed v4's beside it), bars 1 and 3 held to pass
  2's verdicts before review as well (with no `--repeat` both bars fail, since "in both
  passes" was not checked; a pass 2 that audited other phones, definitions, claims file or
  claim ids, or whose run record names no phones, is refused; one missing any claim's verdict
  fails both bars), and for v6 bar 10: decided
  recall whose unrounded Wilson 95% lower bound is above v5 pass 1's 10 of 99 (10.1%), over a
  key with at least 30 Supported and 30 Contradicted (Arsh's card, 2026-12-15). `--plan v4` stays the default and its bar decisions are
  unchanged; every report gains the new measures (JSON `plan` and `bars`, card rows and a column). Adds `docs/validation/PILOT_CLOSED_CASE.md` (draft for Arsh): examiner answers sealed
  by SHA-256 before the run and re-hashed after it, Mabillon's verdicts kept in a separate copy, every claim in the document scored, unreviewed verdicts compared,
  stop on any confirmed false Supported or Contradicted, only tallies leave the examiner's
  computer; and its answer-sheet template. The run driver (`hickman_run.py`) now maps each
  claim to the opening part of its printed paragraph, not the last part, and stops before any
  model call unless the paragraph's stored parts, joined, read as the claim's text: the
  affidavit reader splits a paragraph that crosses a page, and the filler read only its tail
  (v4 5 of 150 claims, v5 6 of 150, counted from the stored case databases; none was decided
  wrong, all were left unproven). The filler still reads only the row a claim names, so for
  those claims it now reads the opening part; the build logs them by id, records them in
  `built.ok` and `run.json` (`split_paragraphs`), and score.md prints them. The driver's SETUP
  is now 7, so a case built under setup 6 (last-row mapping) is refused on resume. Eval tooling and docs only: no file under `core/`.
- Where: PR #294
- Verified: tests/test_validation_card.py, tests/test_validation_score.py,
  tests/test_validation_run.py and tests/test_score_leapp.py pass locally (276 tests); new tests cover decided recall, the
  baseline, bar 4's wording under v5 and v6, pass 2's errors in bars 1 and 3, bar 10 at its edge
  (17 of 100 passes; 16 of 100, whose bound rounds to 10.1% but is under 10 of 99, fails; v5's
  own 10 of 99 fails; a key short of 30 Supported fails) an unknown plan refused before
  anything is written, a pass 2 from another case refused, a partial pass 2 failing bars 1 and
  3, no pass 2 failing bars 1 and 3 under v5 and v6, a setup 6 case refused on resume, and a
  split paragraph mapped to its opening part. Not run on any v6 data (none exists yet).
- Open: the filler reads one stored row per claim, so a paragraph stored in parts is still
  read in part (now its opening part, before its tail); reading the whole paragraph is a filler
  change owed by the accuracy work, and v6's go/no-go needs 0 such claims. The v6
  pre-registration is signed (2026-12-15) in the project files and joins the repo as
  `eval/validation/PREREGISTERED_v6.md` in a later PR. The closed-case protocol has not been
  run with any examiner.
- Affects: none (validation measurement and pilot procedure; no capability, privacy or
  customer-facing claim changes; no number is newly quotable)
- Status doc: pending: header "Other versions": "validation scorer 1.6.0" (as the 2026-11-20
  entry's pending edit sets it) becomes "validation scorer 1.7.0 (decided recall and the
  always-Unproven baseline on the card, `--plan v5|v6` bars; #294)"; section 11 (Pilot
  readiness), beside the onboarding and feedback form docs, add "closed-case comparison
  protocol (`docs/validation/PILOT_CLOSED_CASE.md`, draft, not yet run with an examiner)".
