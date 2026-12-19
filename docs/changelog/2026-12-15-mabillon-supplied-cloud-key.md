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
    would otherwise win over the new one. A case that already holds a sealed key pre-selects
    "Only this case", and a form sent without a choice keeps sealing there, so a replaced key
    never moves out of the case's encryption unnoticed. cloud.json is written through a unique
    owner-only temporary file, so two saves at once never share one and a stale one is never
    reused. `save_key(..., every_case=True)` in `core/llm/cloud.py`.
  - The form's text says "The key Mabillon gave you, or your firm's own key if its Anthropic
    account has zero data retention in writing" (was "Your own key, from your firm's Anthropic
    account"). The signed attestation text is unchanged.
  - With no key saved, the message is "no cloud key is saved yet: paste it in Set up" (was a line
    naming `MABILLON_ANTHROPIC_API_KEY` and the config file path, shown on Set up, in the run's
    config and in the report). The command line (`mabillon audit`, `claims propose`,
    `hickman_run --cloud`) adds a line naming the variable.
  - A cloud call that fails now pauses with one plain sentence: key not accepted (401), refused
    for the model (403), spending limit reached, rate limited (429), Anthropic busy or down (5xx),
    no connection; a key from the environment is to be changed there. The error type, HTTP
    status and Anthropic's request id follow in brackets. A known failure no longer shows the
    API's error body; a failure of no known kind still shows its first 200 characters, any key
    in it blanked (`plain_failure`). The audit log is unchanged, and as before it does not hold
    the error of a call that got no answer.
  - Bug reports are withheld if they contain an `sk-ant-` key (second line of defense; the
    report never included the key).
  - Privacy text names the supplied key, in Arsh's approved wording (2026-12-15 07:08Z):
    `docs/SECURITY_PRIVACY.md` cloud key bullet, the opening of `docs/install.md` and of
    `docs/PILOT_ONBOARDING.md`. The same sentence goes in `docs/install-mac.md`, and
    `docs/ARCHITECTURE.md` and the `core/llm/cloud.py` and `core/casework/cloud.py` docstrings
    no longer say the key is the expert's own. A second set, approved by Arsh 2026-12-15 07:58Z after
    the privacy review: `docs/SECURITY_PRIVACY.md` limitation 2 tells the expert to pick "Only
    this case" to keep the key sealed, a new limitation 6 says a key saved for every case on
    Windows is protected only by the user account (no DPAPI yet), and `docs/SUPPORT.md` no
    longer says Mabillon writes no log file (what it prints goes to Mabillon.log) and names the
    key check. After #296 merged, its section 4 line says `cloud.json` is used when the
    expert saves a key "for every case (or outside a case)" (same approval).
- Where: PR #302
- Verified: new `tests/test_key_sweep.py` plants one key and searches every output for it: a full
  cloud run of synthetic case01 through `eval/validation/hickman_run.py` that finishes (case
  database, audit log, report, results zip, run.json, progress log) and one that pauses on an
  error repeating the key, the output and error streams the apps keep in Mabillon.log, every Set
  up and Help page, the bug report, and the pause message; the key is only in the file it was
  saved to (sealed in the case, it never appears as text). New and updated tests in
  `tests/test_cloud.py`, `tests/test_recovery_key.py` and `tests/test_bug_report.py` pass
  locally (Python 3.12, Linux, 2026-12-15); full `make check` and
  the eval run in GitHub CI (numbers in the PR description). The spending-limit wording matches
  Anthropic's error text by words ("usage limit", "credit balance"); the exact text Anthropic
  sends when a workspace cap is hit is unverified.
- Open: no key ships inside the installer (on purpose). Keys still sit unencrypted in
  `cloud.json` when saved for every case; on Windows the 0600 mode does nothing and the file
  takes the user folder's permissions (DPAPI storage not done). The sweep does not cover a
  case bundle export. Real use needs Mabillon's company, Anthropic organization and written zero data
  retention first.
- Affects: privacy (a key pasted in an encrypted case is now stored on the computer, not sealed in
  the case, unless the examiner picks "Only this case"); customer-facing claims (who supplies the
  key).
- Status doc: pending: section on what Opus does (line starting "- **What Opus does"): replace
  "using the expert's own key from" with "using the key the expert saved (one Mabillon supplies,
  or the firm's own with zero data retention), from", and after "`~/.mabillon/cloud.json`
  (owner-only file)" add "; a key pasted in an encrypted case goes in that file for every case
  unless the expert picks this case only (#302)". Models table, Claude Opus 5.5 row: after "with a
  key set up on the expert's computer" add " (Mabillon-supplied or the firm's own)". Known gaps, item 8:
  replace "a key saved for a plain (unencrypted) case, or before a case is open, is an owner-only
  plain file (an encrypted case seals its own key under the case key)" with "a key saved for
  every case (the default in an encrypted case too), or before a case is open, is an owner-only
  plain file; a key is sealed under the case key only when the expert picks Only this case
  (#302)". Item 10: replace "depends on the expert's own account" with "depends on the
  organization of the key the expert saved (Mabillon's or the firm's)". Section 11 (Pilot
  readiness), the opt-in cloud item ("Opt-in cloud (#68) is available"): replace "the expert has
  checked their Anthropic account's retention (ZDR or not)" with "the Anthropic organization of
  the key the expert saved (Mabillon's or the firm's) has zero data retention in writing", and
  replace "the key is saved into the encrypted case with" with "the key is saved in the encrypted
  case with Use it for: Only this case, and with".
