## 2026-12-15: CI runs the tests in parts at once: 4 on Windows, 2 on Linux (#314)
- Changed: the Windows `make-check` job ran the whole suite (about 6,100 tests) in one job and
  took 29 to 42 minutes on 2026-12-15, and main must be green before the next merge, so it set
  the pace of every merge. The `checks` workflow now runs the tests in parts at once, split by
  test file (`tools/pytest_shard.py`, a pytest plugin used only when asked for): 4 parts on
  Windows, 2 on Linux. Every part collects the whole suite and keeps its own files; a file is
  never split. Files go to parts by a checked-in time table (`tools/test_shard_weights.json`,
  seconds per file), slowest first to the part with the least time so far; a file with no time
  counts as the median. The table only balances the parts: it never decides whether a test
  runs. Lint and the eval gate run once per OS, in part 1. A new last job, `make-check (all
  parts, every test once)`, reads what each part collected, kept and ran, and fails unless every
  part passed, all parts collected the same suite, and together they ran every collected test
  exactly once. No test is dropped, skipped or changed; a plain `make test` / `make check`
  runs everything as before. `docs/MERGING.md` says the last job is part of a green `checks`.
- Where: PR #314 (branch `claude/project-thread-vkvt53`).
- Verified: `tests/test_pytest_shard.py` (27 tests): every split gives each file exactly one
  part, the same whatever the collection order; a file with no time counts as the median; the
  check catches a missing part, a test run twice or in no part, a kept test that did not run, a
  part that collected a different suite and a failed part; three real pytest parts on a small
  suite together run it once. CI on this branch (GitHub runners, 2026-12-15): on 354f8c2 and
  cd2052e every part passed and the last job found all 6,105 tests run exactly once on each OS.
  Windows part jobs took 7.7, 9.8, 15.4 and 10.4 min, then 7.4, 9.5, 10.2 and 10.9 min (the
  same split; the same files ran 863 s in one run and 556 s in the next, so runner speed varies
  a lot); Linux parts 6 to 8 min; the whole workflow 15.8, then 11.1 min (was 29 to 42 min for
  the Windows job alone). The first table came from a local Linux run; it is now the Windows
  table from cd2052e (2,032 s of tests, about 508 s a part). With it, on bdc4601: Windows
  parts 8.0, 12.7, 7.5 and 10.6 min (399, 710, 402 and 591 s of tests), Linux 5.5 and 7.0 min,
  the whole workflow 13.0 min, again every test once. Three runs, so the spread is a sample, not
  a bound: a slow runner can still push one part past 12 minutes.
- Open: the time table goes stale as tests are added; that can only unbalance the parts. The
  last job prints a fresh Windows table in its log (and uploads it as `test-shard-weights`)
  to copy in when it does. Each part pays its own setup (about 1 minute on Windows) and collection (about 15 s).
- Affects: performance (CI wall time only). No capability, verdict path, model, privacy or
  network use, benchmark or customer-facing claim changes.
- Status doc: pending: in "CI (GitHub Actions `checks`, ...)" (the paragraph after the eval
  table), after "runs the same `make check` on every push" add ", with the tests split by test
  file into parts that run at once (4 on Windows, 2 on Ubuntu) and a last job that checks the
  parts together ran every collected test exactly once (#314)".
