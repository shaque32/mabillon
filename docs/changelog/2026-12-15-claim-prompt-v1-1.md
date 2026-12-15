## 2026-12-15: Claim proposal prompt v1.1 (signed by Arsh)
- Changed: `core/audit/prompts/claims.md` v1.0 to v1.1, Arsh's exact wording ("approved"
  2026-12-15 07:10Z in the claim extraction validation thread). The claim extraction check
  (PR #298, case01/03-06, two Opus 5.5 passes) found that v1.0's "split sentences that join
  several facts" detached a message's date and sender from its quote, so 24-27% of proposals
  named their record only as "the message" (bar B5 at most 2%); qualifiers and scope words were
  dropped (B3); and 51-54 proposals were typed communication/timing/count while saying more than
  the records show (B4). v1.1 keeps one record's details in one claim, never allows a claim that
  names its record only as "the message", "the call" or "that text", keeps qualifiers, scope and
  negations, and types a claim by its strongest part. Only the prompt text changes; the
  placeholder (`{paragraph}`), the output schema and the code are unchanged. The recorded
  prompt version (content hash) changes for every new claim proposal.
- Where: branch claude/project-thread-hpp3hd-prompt
- Verified: claim tests (`tests/test_claims.py`, `tests/test_claims_propose.py`,
  `tests/test_review.py`, `tests/test_start_case.py`, `tests/test_probe_layout.py`): 77 passed.
  `make eval` identical to main apart from the build's dirty flag (claim proposal is not on
  the eval's scored path). No model call, $0. Cloud container, Linux x86_64, 2026-12-15.
- Open: unmeasured. v1.1 has not been run on any document; whether it meets bars B1-B6 is
  measured once, on the sealed re-measure set, after the reader fix (#300) and the Accept all
  guard (#301) merge, with Arsh's separate spend OK. case03-06 are spent for B3-B6. The guard
  (#301) stays the code-side protection whatever the prompt does.
- Affects: capabilities (the claims proposed from a document); no privacy, network or
  performance change; no customer-facing claim.
- Status doc: pending: section 1 "Signed prompts on main": "claims v1.0" -> "claims v1.1 (signed
  2026-12-15: keeps each record's details in one claim, keeps qualifiers and scope, types a
  claim by its strongest part; unmeasured)".
