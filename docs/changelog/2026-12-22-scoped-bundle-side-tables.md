## 2026-12-22: The default bundle of a LEAPP case exports again (#370)
- Changed: the default (scoped) `export-bundle` was refused for any case holding a stored message
  service or call kind on a message or call no verdict cites, which is most LEAPP cases: "the
  bundle would not pass verify-bundle (its message_services rows are not the ones its import
  logged)". The export left those rows out of the bundle but did not list them by hash, because
  the list of record tables it hashes (`WITHHELD_ROWS`, `core/bundle/export.py`) did not name the
  two side tables. It does now, from one table (`_SIDE_ROWS`) that also decides which of their
  rows ship. Nothing wrong was ever written: the export checks its own bundle first and refused.
  `--include all` and `--include records` were not affected. Each of #289 (the side tables) and
  #299 (the import digest) passed alone; no test exported a LEAPP case. Found by the independent
  re-run of the fidelity bars. A case that lacks the two tables, whose import logged no row in
  them, still previews.
  Also written down, not fixed: in a bundle without a run's model calls, the start time of the
  run that filled the assumptions can be edited and verify passes. `docs/bundle.md` and
  `verify.NOT_BOUND` now list it, and verify's line about that run says so. No verdict reads it.
- Where: PR #370
- Verified: 19 new tests on a synthetic iLEAPP phone (`tests/test_bundle_side_rows.py`): it
  exports and verifies under all 128 combinations of parts, with the left-out rows counted and
  hashed; every digested table a scope can trim must be one it lists by hash, so a later side
  table fails there first; and an edited, added, dropped or moved side row, or a changed, dropped
  or added hash of a left-out one, fails in 16 scopes (none, each part alone, all but each, all).
  None of the 19 passes without the change. A 20th shows the start-time edit passing and being
  named. On the public v5 phones (main d3821161, free replay, cloud
  container, 2026-12-22): the default export was refused before and now writes and verifies with 0
  failures, 2,169 call kinds and 1,129 services left out by hash; the whole-case export before
  and after differs only in the export time in `METHOD.md` and `bundle.json`. The Android 13 and
  iOS 15 public phones' default exports also verify.
- Open: that start time could be checked against the time in the run's id (a later PR). A scoped
  bundle of such a case made with this version fails the verify-bundle of an older Mabillon
  ("leaves out rows this scope ships whole"); bundle.json names the commit that wrote it. The
  format stays 1.3.0: no older version could write one.
- Affects: capabilities
- Status doc: pending: section "Reproducibility bundle (#104)", after "Bundle format 1.3.0 (#299)
  ... lists what it does not bind": add "A scoped bundle lists the message services and call kinds
  it leaves out by hash too (#370); before that, the default export refused most LEAPP cases."
