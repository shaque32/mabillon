## 2026-12-15: Cloud key: paste once for every case, plain failure messages (#302)
- Changed: Arsh chose (2026-12-15) that pilot examiners use a key Mabillon supplies from its own
  Anthropic organization, one capped key per examiner, rather than finding their own. This PR
  makes the app fit that; it adds no network call and no server, and the base URL stays pinned to
  `api.anthropic.com`.
  - Set up's key form, in an encrypted case, asks where the key goes: "Every case on this
    computer" (the default; `~/.mabillon/cloud.json`, owner-only, not encrypted) or "Only this
    case, encrypted with the case's key" (sealed as before). Before, a key pasted in an encrypted
    case was always sealed in that case only, so with encryption on by default an examiner
    pasted it again for every case. Saving for every case drops a key sealed in that case, which
    would otherwise win over the new one. `save_key(..., every_case=True)` in `core/llm/cloud.py`.
  - The form's text says "The key Mabillon gave you, or your firm's own key if its Anthropic
    account has zero data retention in writing" (was "Your own key, from your firm's Anthropic
    account"). The signed attestation text is unchanged.
  - With no key saved, the message is "no cloud key is saved yet: paste it in Set up" (was a line
    naming `MABILLON_ANTHROPIC_API_KEY` and the config file path, shown on Set up, in the run's
    config and in the report).
  - A cloud call that fails now pauses with one plain sentence: key not accepted (401), refused
    for the model (403), spending limit reached, rate limited (429), Anthropic busy or down (5xx),
    no connection. The error type and HTTP status follow in brackets; the API's error body no
    longer reaches the screen (`plain_failure`). The audit log is unchanged.
  - Bug reports are withheld if they contain an `sk-ant-` key (second line of defense; the
    report never included the key).
- Where: PR #302
- Verified: new and updated tests in `tests/test_cloud.py`, `tests/test_recovery_key.py` and
  `tests/test_bug_report.py` pass locally (Python 3.12, Linux, 2026-12-15); full `make check` and
  the eval run in GitHub CI (numbers in the PR description). The spending-limit wording matches
  Anthropic's error text by words ("usage limit", "credit balance"); the exact text Anthropic
  sends when a workspace cap is hit is unverified.
- Open: no key ships inside the installer (on purpose). Keys still sit unencrypted in
  `cloud.json` when saved for every case (Windows DPAPI storage not done). Customer-facing
  privacy text that says the examiner uses their own key (`docs/SECURITY_PRIVACY.md` cloud key
  line, `docs/install.md` opening, `docs/PILOT_ONBOARDING.md` opening) awaits Arsh's approved
  wording. Real use needs Mabillon's company, Anthropic organization and written zero data
  retention first.
- Affects: privacy (a key pasted in an encrypted case is now stored on the computer, not sealed in
  the case, unless the examiner picks "Only this case"); customer-facing claims (who supplies the
  key).
- Status doc: pending: section on what Opus does (line starting "- **What Opus does"): replace
  "using the expert's own key from" with "using the key the expert saved (one Mabillon supplies,
  or the firm's own with zero data retention), from", and after "`~/.mabillon/cloud.json`
  (owner-only file)" add "; a key pasted in an encrypted case goes in that file for every case
  unless the expert picks this case only (#302)". Models table, Claude Opus 5.5 row: "expert's own
  key" becomes "key the expert saves (Mabillon-supplied or the firm's own)".
