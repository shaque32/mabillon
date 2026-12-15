## 2026-12-15: filler 19, a person tied to a checked claim only through an account
- Changed: `core/audit/assumption_filler.py` filler 18 -> 19. `unbound_person` now returns a gap
  when a communication, timing or count claim names a person whom its core rows tie to the
  records only through an account (an expert-confirmed identity link or phone-owner
  stipulation, by account id or handle), no core row names that person in `person_ids`, no core
  row is an identity assumption, and every core row has checks. The claim stays unproven with
  the reason "the claim names X, tied to the records only through an account, and no identity
  assumption tests that they used it". Why: rule 3d'' (rules 0.7.0, #288) reads `person_ids`
  only, so such a claim counted as naming no person and an open model "complicates" on its
  checked time would not block a SUPPORTED (Claude review on #288; Arsh 2026-12-09: "Merge as
  signed, fix gap later"). A handle naming no person (a display name the claim only quotes) is
  the claim's own words, which the check reads literally; a handle tied to a named person is the
  account case above (Claude review on #289). A claim with a core row no check reads (an event)
  is not affected: it cannot reach a checked SUPPORTED. No signed file changes.
- Where: branch claude/project-thread-os36w5
- Verified: new test in `tests/test_assumption_filler.py`; free replay of stored filler answers
  and labels (no model call, $0, recount tool in baker/validation/coverage-recount, cloud
  container Linux x86_64, 2026-12-15), main `87153df` against this branch: v5 (150 claims),
  Android 13 (150) and iOS 15 (106) unchanged, 0 false Supported and 0 false Contradicted.
  Before the fix, a scan of the same three phones found no checked claim naming a person bound
  only through an account. Full suite and eval: see the PR body.
- Open: it also refuses such a claim when no label is open at all, where 0.6.0 and 0.7.0 gave a
  code-checked SUPPORTED on the expert-confirmed link alone (safe side; none on the three
  phones). Synthetic and public data, not real-case validation.
- Affects: capabilities (fewer code-checked SUPPORTED claims in this one shape)
- Status doc: pending: where the #288 entry's rule 3d'' edit lands, add after it "The filler
  (19) keeps a checked claim unproven when a person it names is tied to the records only
  through an account and no identity assumption tests them, so 3d'' never reads such a claim
  as naming no person."
