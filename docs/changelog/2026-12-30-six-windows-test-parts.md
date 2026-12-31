## 2026-12-30: Tests for eleven unguarded checks, and Windows tests in six parts (#406)
- Changed: eleven safety checks in `core/audit/rules.py`, `core/audit/checks/timing.py` and
  `core/bundle/verify.py` could be removed with every test still passing; each now has a test that
  fails without it. GitHub runs the Windows tests in six parts instead of five, with a refreshed time
  table (`tools/test_shard_weights.json`), because the tests keep growing. No product code changes, no
  time limit is raised and no test is skipped.
- Where: PR #406
- Verified: 2026-12-30: each of the eleven checks taken out in its own copy, 11 of 11 caught. The full
  GitHub run on a01f825f is green; its six Windows parts took 16 to 25 minutes each, against a limit
  of 45.
- Open: 48 rows of the time table name test files that are not on main yet, with times estimated from
  local runs. They balance the parts and never decide what runs.
- Affects: none (tests and CI only)
- Status doc: pending: the paragraph on CI: replace "(4 on Windows, 2 on Ubuntu)" with "(6 on
  Windows, 2 on Ubuntu)".
