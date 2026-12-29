## 2026-12-29: The citation tracer reads why a claim was not tested (0.8.3)
- Changed: #399 rewords what an untested claim's page, the claims list and the report say, and adds
  a second opening sentence for a claim whose typed words do not fit while a call may hold them. The
  tracer knows the new sentences and no longer the old ones. `eval/fidelity/not_tested.py` (new)
  also holds the logged reason to the case: the opening sentence and the reason must say the same,
  the reason that a call may hold the words must come first, each call it names must be a call of
  the case, and each message must hold words the claim quotes.
- Where: PR #399
- Verified: 2026-12-29, on 4b771bf1 and again on fa631a60, cloud container, $0: 0 mismatches on the
  962 pages of the three public development phones audited again (v5, Android 13, iOS 15), and all
  406 verdicts as on main 7a279d8d. None of those claims takes the new opening sentence. A case01
  claim made for it, audited and drawn by the app, does (tests/test_fidelity_not_tested.py), and
  each changed or false sentence there is found.
- Open: that a named call was in the claimed time and is of the people the claim names is not worked
  out again by the tracer; `tests/test_told_or_typed.py` holds it.
- Affects: none (evaluation only)
- Status doc: pending: in the version list, the citation tracer's version becomes 0.8.3.
