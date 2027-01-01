## 2027-01-01: `verify-bundle` finds the claim search's model run bound
- Changed: `mabillon verify-bundle` ended "partly verified" (exit 2) on every whole bundle of a case
  with the claim search on, and of a case whose audit had stopped once. It said that the model run
  "is named by no audited row". The log did bind it: each round's entry covers its call with the
  model run it names. The list of bound runs read only this audit's claim entries; it now reads
  every logged claim and search round (`core/bundle/verify.py`). Nothing stored or exported changes,
  so the bundle version stays 1.8.0. A model run that changed after its calls were logged still
  fails. Found by a free rehearsal of the v6 run with the search on.
- Where: local only
- Verified: `tests/test_claim_search.py` has a case with two audits' search runs, which fails
  without the fix; it and the bundle tests pass (475, cloud container, 2027-01-01). Three rehearsal
  bundles (unbroken, stopped twice, cap reached) verify in full, as the session that ran them
  reports.
- Open: a bundle that leaves out its model calls (the default) still names the runs it cannot bind.
- Affects: capabilities (what `verify-bundle` reports)
- Status doc: no change
