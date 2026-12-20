## 2026-12-15: filler 21, an identity row for a person tied to a checked claim only through an account (#311)
- Changed: `core/audit/assumption_filler.py` filler 20 -> 21 (main holds 20 from #289; first written as 19 -> 20, renumbered twice as other filler PRs landed first). A new last step of `code_fills`
  (`_tie_account_people`, run by the first pass and by the testability step's repair) adds a
  core, code-made `person_identity` row ("dp_garage belongs to PETROV"), which no check reads,
  when all of these hold: the claim is a communication, timing or count claim; some core row is
  a time row; every core row has checks; and the claim names a person (outside quoted words, as
  `unbound_person` reads names) whom no core row names in `person_ids` and no core identity row
  ties, but whom a core row ties through an account it names by id or handle, by an expert's
  confirmed identity link or device_owner stipulation. Nothing is added when a core row names
  someone in `person_ids` and no core row is an identity row, since neither 3d'' nor 3d' can
  free the label then; with any core identity row (3d' applies whoever it ties) the row is still
  added, even when code has put the recipient in the time row's `person_ids` (Claude duet and
  Grok on eeef040: "PETROV sent a message from ... dp_garage to REYES" with a `same_account` row
  about other handles was a checked SUPPORTED). Why: rule 3d'' (rules 0.7.0, #288) reads
  `person_ids` only, so such a claim counted as naming no person and an open model
  "complicates" on its checked time did not block a code-checked SUPPORTED, with the person's
  use of the account untested (Claude review on #288; Arsh 2026-12-09: "Merge as signed, fix
  gap later"). With the row the claim keeps all its checks, so a failed one still contradicts
  it, but a SUPPORTED needs the expert to accept the row. A handle naming no person (a display
  name the claim only quotes) is the claim's own words and the check reads it literally; a
  handle tied to a named person is the account case (Claude review on #289). `unbound_person`
  keeps its behavior; its name and binding reads moved into `_named_people`, `_stated_spans`
  and `_binders`. No signed file changes.
- Where: PR #311
- Verified: new tests in `tests/test_assumption_filler.py`, including the #288 gap case built
  failing first (filler 20 rows plus an open label: SUPPORTED under rules 0.7.0; filler 21:
  UNPROVEN, and CONTRADICTED when the time check fails). Free replay of stored filler answers
  and labels (no model call, $0, recount tool in baker/validation/coverage-recount, cloud
  container Linux x86_64, 2026-12-15), main `87153df` against this branch: v5 (150 claims),
  Android 13 (150) and iOS 15 (106) unchanged in rows, tiers and verdicts; checked SUPPORTED
  turned UNPROVEN: 0 on each; 0 false Supported and 0 false Contradicted. Re-run 2026-12-17 after merging main `34a5f70`
  (this change renumbered filler 20): again unchanged, 0 false. After the 12-19 fix (identity row
  with a named recipient), replay against `eeef040`: unchanged on all three, 0 false; the new
  `code_fills` test fails on `eeef040`. Re-run 2026-12-20 after merging main `38a4eb3` (#289, #307, #308; this change
  renumbered filler 21): replay unchanged on all three (outputs identical to main), 0 false; `make eval`
  main and branch identical (case01 model-free 1.00 PASS, unreviewed 0.55 report only, hostile
  PASS, case02 aggregate 0.90, 0 false supported). `make eval` on the
  same container and date, main and branch identical: case01 model-free 1.00 (PASS, 0 false
  supported), unreviewed 0.70 (report only), hostile PASS, case02 aggregate 0.90 with 0 false
  supported. Model-free pipeline on case03 to case06, main and branch: no verdict changes
  (SUPPORTED counts unchanged on each).
- Open: the row is added whether or not a label is open, so such a claim no longer gets a
  code-checked SUPPORTED on the expert-confirmed link alone, as it did under 0.6.0 and 0.7.0
  (none on the sets above). The row is retrieved and labeled like any row, and it is covered
  only when the expert (or counsel) accepts a record supporting it; dismissing the open label
  alone no longer clears the claim, as it did under the 0.6.0 guard (Claude review round 2 on
  #311). If that proves too heavy, the alternative is a rules change Arsh signs that reads such
  a person in 3d'' itself. Rule 3d' (0.6.0) still lets a label through beside any core identity
  row, including contact_entry and same_account rows whose checks do not test who acted;
  unchanged here (signed scope). Assumptions an expert types skip the filler, so rule 3d'' still
  reads them by `person_ids` alone; closing that needs a rules change Arsh signs. Synthetic and
  public data, not real-case validation.
- Affects: capabilities (fewer code-checked SUPPORTED claims in this one shape)
- Status doc: pending: where the #288 entry's rule 3d'' edit lands, add after it "Filler 21 adds
  a core identity row, which needs the expert, to a checked claim with a time row when a person
  it names is tied to the records only through an account, so 3d'' never reads such a claim as
  naming no person."
