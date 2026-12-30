## 2026-12-29: Every way a case closes drops its key and its text from memory (#402)
- Changed: in the app, a case closed because its `case.key` was damaged or could not be read, or
  because it unlocked (or was just made) but did not open, left its key and text in memory. Every
  way the app closes a case now drops both and stops a running job on it (`ui/app.py`, `_shut`).
  One part that fails to drop its text no longer stops the next (`core/encryption.py`, `_locked`).
  The names and identifiers the assumption filler read, the prompts of a finished local audit, and
  what a job was still reading when its case closed go too (`core/casework/jobs.py`). Lock's
  message no longer says a passphrase opens a case whose key file is missing. The case list shows a
  case or cases folder it cannot read instead of an error page. An encrypted case that is busy (an
  audit saving a claim) is waited for up to 10 seconds, not 5, and then called busy, not locked
  with a wrong key. An audit stopped because its case closed says so in the audit log, and names no
  examiner.
- Where: PR #402
- Verified: new tests with a damaged and an unreadable `case.key` check that the key, the Selection
  index and the audit's records are gone, and that a running audit keeps no new copy. The same for
  each way the app closes a case.
- Open: a recovery key the examiner has not yet said is written down stays in memory when a case
  closes by itself, on purpose: it may be the only copy, and is shown again when the case opens. A
  case left by opening another one stays unlocked, as before (the case list shows it as
  open), until it is locked or Mabillon closes. The local model library may keep its last prompt's
  tokens until the next prompt or until Mabillon closes; read in its source, not measured.
- Affects: privacy
- Status doc: pending: §8 item 5: in the sentence #397 adds there, replace "not everything: some of
  what was read or typed last, and a recovery key not yet written down when the folder went away,
  can stay there until Mabillon closes, and Python cannot promise to wipe memory (#397)." with "not
  everything: a recovery key not yet written down when the folder went away, and the last prompt
  the local model library read, can stay there until Mabillon closes, and Python cannot promise to
  wipe memory (#397, #402). A case left by opening another one stays unlocked until it is locked
  or Mabillon closes (#402)."
