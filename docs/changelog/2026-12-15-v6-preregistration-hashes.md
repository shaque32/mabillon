## 2026-12-15: v6 pre-registration hashes on main before the run (#317)
- Changed: adds `eval/validation/PREREGISTERED_v6_HASHES.md` with the SHA-256 hashes of the
  two texts Arsh signed for v6 (plan and amendment 1) and the signing time (2026-12-15
  07:10:32Z). The texts themselves name the held-out data, so they join the repo only after the
  `validation-v6` tag; this file puts a public timestamp on them before the run.
- Where: main (#317, merged 2026-12-15)
- Verified: the hashes match the signed files in the project files (sha256sum, 2026-12-15).
  Docs only; no code, test or eval change.
- Open: the full texts land after the tag as two byte-exact files, `PREREGISTERED_v6.md` (plan)
  and `PREREGISTERED_v6_AMENDMENT_1.md`, each matching its hash, with a test. v6 has not run.
- Affects: none
- Status doc: no change
