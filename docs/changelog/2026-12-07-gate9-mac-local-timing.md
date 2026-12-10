## 2026-12-07: Pilot gate 9 met; Mac local case01 timed (#286)
- Changed: Arsh timed the local half of gate 9 on his MacBook Air M4 (24 GB) on 2026-12-07, so
  `docs/PILOT_GATES.md` now records both halves and marks gate 9 Met (16 of 19 gates met; gate
  16 is the only gate still open for the first pilot).
- Where: PR #286
- Verified: from the logs Arsh pasted in the project chat (UTC dates printed before and after
  each command; summary in project files, baker/gate9-2026-12-07/README.md). Main `39e3fa8`
  (clean tree, as the audit's `run.json` records in `versions.build`; Arsh read it out on the Mac),
  Qwen3-14B Q4_K_M. Claim proposal (`python -m eval.probe.claim_recall --models <file>`, the file a
  one-entry JSON list holding the Mac app's installed model config, `~/.mabillon/model.json`, or
  `~/.baker/model.json` where that is the one present): 9 min 26 s (566 s; probe wall 565.1 s),
  17 calls, recall 85% (17 of 20 gold claims), 24 proposed, 5 dropped. Audit on the 20 gold
  claims with the model filling the assumptions (`python -m eval.run_pipeline --mode real`):
  3 h 30 min 46 s (12,646 s), 157 items stored, 11 labels dropped, verdicts after the simulated
  expert 2 contradicted, 3 supported, 15 unproven. Synthetic data only. Docs-only change;
  `make check` runs in CI.
- Open: one run each. Verdict accuracy of the Mac run was not scored (the log has verdict counts
  only; its predictions stay on the Mac). Key evidence was retrieved for 6% of 71 key records and
  4 of 20 claims were ready for the expert, so local mode's evidence retrieval is weak on this
  case. The cloud half ran on `dfee448` and the local half on `39e3fa8`, which includes #283's
  assumption-filler changes, so the two halves are not on the same code.
- Affects: performance (first timed local case01 on current main), customer-facing claims (pilot
  readiness: gate 9 met; `docs/PILOT_ONBOARDING.md` now states the measured synthetic-case
  runtimes); no capability or privacy change.
- Status doc: pending: section 11, change the gate count to "16 of 19 met" and add "Gate 9 is met:
  the local half was timed on 2026-12-07 on the MacBook Air M4 24 GB (main 39e3fa8, Qwen3-14B
  Q4_K_M: claim proposal 9 min 26 s, recall 85%; audit on the gold claims with the model filling
  the assumptions 3 h 31 min, key evidence retrieved 6%, accuracy not scored). Open for the first
  pilot: gate 16." This replaces the "Mac local half is open" clause from the 2026-12-06 entry.
  Section 11, "Before a first real case": remove item 1 ("Time a full local case01 on the Mac")
  and renumber. Section 7, "case01, real pipeline, simulated expert" table: replace the
  "Qwen3-14B Q4 | not measured end to end on current code" row with this one line:
  `| Qwen3-14B Q4_K_M, no sheet (model fills the assumptions) | not scored (2 contradicted, 3 supported, 15 unproven) | not scored | 3 h 31 min audit only (claim proposal of 9 min 26 s not included) | $0 | MacBook Air M4, 24 GB | 2026-12-07 |`
  and replace "A full local case01 run on current main has not been timed. Treat any local runtime
  as **unverified** until `eval/probe/time_case.py` is re-run on the Mac." with "A full local
  case01 run was timed on 2026-12-07 (main 39e3fa8, one run, gate 9): claim proposal 9 min 26 s,
  audit 3 h 31 min, key evidence retrieved 6%." Rename that subsection's heading "**Local 14B
  speed (unverified for today's code)**" to "**Local 14B speed (one timed case01 run on
  2026-12-07; the other figures are per call or projected)**".
