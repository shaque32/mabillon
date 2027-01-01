## 2026-12-31: Linux tests in three parts (#424)
- Changed: GitHub runs the Linux tests in three parts instead of two, with a refreshed time table
  (`tools/test_shard_weights.json`), because the tests keep growing. On main 8bc78d68 part 1 of two
  passed all its tests in 43 minutes, and the job was then stopped at its limit of 45 minutes in the
  eval gate. No product code changes, the time limit stays and no test is skipped.
- Where: PR #424
- Verified: 2026-12-31: with the seconds each test file took on GitHub in the run on 9246a620 (the
  same code as main 8bc78d68), the table gives Linux parts of 22 to 25 minutes and Windows parts of
  27 minutes of tests. The parts together still have to run every collected test exactly once
  (`make-check (all parts, every test once)`).
- Open: 45 rows of the time table name test files that are not on main yet, with times estimated
  from local runs. They balance the parts and never decide what runs. A slow machine takes longer.
- Affects: none (tests and CI only)
- Status doc: pending: in the paragraph on CI, "(6 on Windows, 2 on Ubuntu, #406)" becomes "(6 on
  Windows, 3 on Ubuntu, #424)"
