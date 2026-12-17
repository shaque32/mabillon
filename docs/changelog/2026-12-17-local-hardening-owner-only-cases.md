## 2026-12-17: Local hardening: owner-only case folders, capped key derivation, no screen key or proxy login in output (#PR)
- Changed: the second part of the privacy validation (plan: `baker/plans/validate-privacy.md`
  in the project files), the local follow-up to #296.
  - Case folders, their `inputs/` and backups are made 0700, and imported copies 0400, on a Mac
    or Linux (`core/casework/cases.py` `owner_only`, `backup.py`, `protect.py`). A case made
    before this is tightened when the screen opens it (`ui/app.py`). `case.key` is written 0600
    with `O_EXCL` (`core/encryption.py`). Windows ignores the modes; the user profile's own
    permissions keep other accounts out there.
  - `case.key` is read before anything in it is authenticated, so a key file asking for costlier
    scrypt settings than Mabillon writes is refused before any derivation runs (`_check_kdf`):
    a changed file cannot make an unlock use gigabytes of memory or run for minutes.
  - The screen drops a connection that sends nothing for 30 seconds (`ui/server.py`), so another
    program cannot hold the one-request-at-a-time screen.
  - With no window, the app prints the screen's address without the launch key
    (`cli/main.py`); what it prints goes to Mabillon.log. The browser still gets the keyed link.
    (Grok, #296 round 1, note 2.)
  - In an encrypted case, if the random rename of an imported copy fails, the import still
    stands and its summary now tells the examiner the copy kept its uploaded name, instead of
    the name sitting in `inputs/` unseen (`core/casework/cases.py`).
  - Cloud pause messages drop any user name and password from URLs in the error text
    (`core/llm/cloud.py` `_error_text`), so a proxy set as `http://user:password@host` never
    shows on the screen. The `cloud.py` docstring now names all the proxy settings the client
    honors (HTTPS_PROXY, HTTP_PROXY, ALL_PROXY, NO_PROXY). (Grok, #296 round 1, note 1, code
    side only.)
  - `docs/SECURITY_PRIVACY.md` gets the last sentence of Arsh's approved edit 3 (owner-only case
    folders and backups on a Mac or Linux; Windows protected by the user folder's
    permissions), held back in #296 until this PR made it true.
- Where: branch claude/project-thread-413trd
- Verified: `tests/test_local_hardening.py` (Linux, Python 3.13, 2026-12-17): every screen route
  refuses a request without the launch cookie; a stalled connection is dropped; folder, input,
  key-file and backup modes; a costlier key file is refused unread; the recovery key and a saved
  API key appear in no stream, bug report, backup, bundle or case-folder file; a failed rename
  is reported; the no-window fallback prints no screen key. `tests/test_privacy_leaks.py` adds
  two: a 400 answer that echoes the request (the excerpt marker) reaches the pause message but
  no stream or log record, and a proxy login is dropped from a pause message (Grok, #296 round
  1, note 3). The rename, no-window and echo tests each fail on the code without their fix.
- Open: Windows folder permissions are not changed; a cases folder placed outside the user's
  profile keeps the permissions of where it is (said in the doc). The SECURITY_PRIVACY.md proxy
  line still names only HTTPS_PROXY, and docs/SUPPORT.md still says Mabillon writes no log file;
  both are customer wording proposed to Arsh, not changed here. The leak scan of a packaged
  Mabillon.log on a Mac install is still unmeasured.
- Affects: privacy; customer-facing claims (SECURITY_PRIVACY.md owner-only sentence, approved
  by Arsh 2026-12-15)
- Status doc: pending: section 5 (External services), after "so other accounts on the computer
  cannot read an open case (`ui/screen_key.py`, #215)." add: "On a Mac or Linux, case folders,
  their inputs and backups are owner-only (0700, inputs 0400, case.key 0600); a key file asking
  for costlier key derivation than Mabillon writes is refused unread; the screen drops a
  connection idle for 30 seconds (#PR, `tests/test_local_hardening.py`)."
