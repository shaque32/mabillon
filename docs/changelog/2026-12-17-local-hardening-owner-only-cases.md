## 2026-12-17: Local hardening: owner-only case folders, capped key derivation, no screen key or proxy login in output (#326)
- Changed: the second part of the privacy validation (plan: `baker/plans/validate-privacy.md`
  in the project files), the local follow-up to #296.
  - Case folders, their `inputs/` and backups are made 0700, and imported copies 0400, on a Mac
    or Linux (`core/casework/cases.py` `owner_only`, `backup.py`, `protect.py`). Cases and
    backups made before this, listed or never opened, are tightened when the screen starts
    (`tighten_home`, `tighten_backups`, called from `ui/app.py`) in Mabillon's own
    `~/Mabillon/cases` and `~/Mabillon/backups`, which are made owner-only too so other accounts
    cannot list case names. Anything else keeps its permissions: the folder `serve --db` names,
    a cases or backup folder the expert named (empty or not) and the older cases and backups in
    it, and a folder a case link points to. New cases and backups are owner-only wherever they
    are made. `case.key` is written 0600
    with `O_EXCL` (`core/encryption.py`). Windows ignores the modes; the user profile's own
    permissions keep other accounts out there.
  - `case.key` is read before anything in it is authenticated, so a key file asking for costlier
    scrypt settings than Mabillon writes is refused before any derivation runs (`_check_kdf`):
    a changed file cannot make an unlock use gigabytes of memory or run for minutes.
  - The screen drops a connection that sends nothing for 30 seconds, or whose request line and
    headers have not all arrived within 60 seconds however slowly they drip in, and answers a
    refused request without waiting on a large or slow body (`ui/server.py`). Each connection
    from a program without the screen key is bounded (a request cut at the deadline is never
    answered or logged as an error), but the screen still answers one connection at a time, so
    a program that keeps several slow connections queued can delay the examiner's screen by
    minutes (pre-existing; a threaded reader would close it). An upload that stalls that long is
    treated as a browser that went away, not filed as a Mabillon error. The timeout covers
    reading a request only: an answer (a large download) is sent with none, and a connection
    that times out before its request line logs one plain line, not a traceback. Tightening is best
    effort: a folder this account cannot read never stops the screen or a backup.
  - With no window, the app prints the screen's address without the launch key
    (`cli/main.py`); what it prints goes to Mabillon.log. The browser still gets the keyed link.
    The keyed link is printed only to a terminal, or when no browser could be started (then it
    is the only way in, and in the packaged apps it lands in Mabillon.log; it dies when
    Mabillon stops). (Grok, #296 round 1, note 2.)
  - In an encrypted case, if the random rename of an imported copy fails, the import still
    stands and its summary now tells the examiner the copy kept its uploaded name, instead of
    the name sitting in `inputs/` unseen (`core/casework/cases.py`).
  - Cloud pause messages drop any user name and password from URLs in the error text, with or
    without a scheme, up to the URL's last "@" (`core/llm/cloud.py` `_error_text`), so a proxy set as `http://user:password@host` never
    shows on the screen. The `cloud.py` docstring now names the proxy settings the client
    honors (HTTPS_PROXY or ALL_PROXY, NO_PROXY, and with none set the Mac or Windows system
    proxy settings; HTTP_PROXY is not used for the https API). (Grok, #296 round 1, note 1,
    code side only.)
  - `docs/SECURITY_PRIVACY.md` gets the last sentence of Arsh's approved edit 3 (owner-only case
    folders and backups on a Mac or Linux; Windows protected by the user folder's
    permissions), held back in #296 until this PR made it true, with its scope narrowed by
    Arsh's approved wording set 2 (2026-12-17): cases and backups made by this version, older
    ones in Mabillon's own folders when it starts, older cases in a folder the expert chose left
    as they were. The same set names every proxy setting in the doc's pinned-endpoint line
    (`HTTPS_PROXY` or `ALL_PROXY`, the Mac or Windows proxy settings, `NO_PROXY`), and replaces
    `docs/SUPPORT.md`'s false "Mabillon writes no log file" with what Mabillon.log holds.
- Where: PR #326
- Verified: `tests/test_local_hardening.py` (Linux, Python 3.13, 2026-12-17): every screen route
  refuses a request without the launch cookie; a stalled connection is dropped; folder, input,
  key-file and backup modes; older cases and backups tightened when the screen starts; folders
  Mabillon does not own left alone; a costlier key file is refused unread; the recovery key and a saved
  API key appear in no stream, bug report, backup, bundle or case-folder file; a failed rename
  is reported; the no-window fallback prints no screen key. `tests/test_privacy_leaks.py` adds
  two: a 400 answer that echoes the request (the excerpt marker) reaches the pause message but
  no stream or log record, and a proxy login is dropped from a pause message (Grok, #296 round
  1, note 3). The rename, no-window and echo tests each fail on the code without their fix.
- Open: a proxy password holding a space is not fully removed from a pause message. A cases
  folder the expert named is not made owner-only, and its older cases are not tightened, so
  other accounts may list or read them (the doc's owner-only sentence holds for Mabillon's own
  folders and for every case and backup made from this version on, and now says so). An examiner's own browser
  (with the screen key) sending an upload slowly is still waited on, by design. A case used only from the command line, before the screen has ever started on this
  version, stays as an older version left it. Windows folder permissions are not changed; a cases folder placed outside the user's
  profile keeps the permissions of where it is (said in the doc). The leak scan of a packaged
  Mabillon.log on a Mac install is still unmeasured.
- Affects: privacy; customer-facing claims (SECURITY_PRIVACY.md owner-only sentence, approved
  by Arsh 2026-12-15, scope and proxy line approved 2026-12-17; SUPPORT.md log line approved
  2026-12-17)
- Status doc: pending: section 5 (External services), after "so other accounts on the computer
  cannot read an open case (`ui/screen_key.py`, #215)." add: "On a Mac or Linux, case folders,
  their inputs and backups are owner-only (0700, inputs 0400, case.key 0600); a key file asking
  for costlier key derivation than Mabillon writes is refused unread; the screen drops a
  connection idle for 30 seconds (#326, `tests/test_local_hardening.py`)."
