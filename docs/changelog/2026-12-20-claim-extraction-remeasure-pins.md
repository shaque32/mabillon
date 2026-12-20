## 2026-12-20: Claim extraction check pins the sealed re-measure PDFs (scorer 1.0.5)
- Changed: `FRESH_DOCS` in `eval/probe/claim_extraction.py` now lists the six PDFs of the sealed
  re-measure set (d1-d6) by sha256, so `run --doc` accepts them and no other file. The hashes
  were taken from the files' bytes; nothing in the set was opened. Eval-only; no product code.
- Where: branch claude/project-thread-hpp3hd
- Verified: `tests/test_claim_extraction_check.py` passes (31), including a new test that checks
  each pinned hash against the sealed files where project files are mounted (skipped in CI).
  No model call, $0.
- Open: the re-measure itself (one run on main, B1-B6 and G1-G2) needs Arsh's spend OK.
- Affects: none (eval tooling only).
- Status doc: no change
