## 2026-12-29: Locking a case clears its text from memory when its key file is damaged (#402)
- Changed: locking an encrypted case whose `case.key` is damaged or cannot be read raised an error
  before the case's text was dropped from memory (the Selection tab's index of messages, and the
  records a running audit holds). Its text is now dropped first and the error still raised
  (`core/encryption.py`, `lock`). One part that fails to drop its text no longer stops the next.
  In the app, a case closed because its `case.key` was damaged, unreadable or missing, because its
  drive went away, or because it unlocked (or was just made) but did not open, left its key and
  text in memory. Every way the app closes a case now drops both and stops a running job on it
  (`ui/app.py`). The names and identifiers the assumption filler read, a refused claim's typed
  words and the prompts of a finished local audit go too. Lock's message no longer says a
  passphrase opens a case whose key file is missing, and the case list shows a case or cases folder
  it cannot read instead of an error page. An encrypted case that is busy (an audit saving a claim)
  is waited for up to 10 seconds, not 5, and then called busy, not locked with a wrong key. An
  audit stopped because its case closed says so in the audit log, and names no examiner.
- Where: PR #402
- Verified: new tests with a damaged and an unreadable `case.key` check that the key, the Selection
  index and the audit's records are gone, and that a running audit keeps no new copy; they fail
  without the fix. The same for each way the app closes a case.
- Open: a recovery key the examiner has not yet said is written down stays in memory when a case
  closes by itself, on purpose: it may be the only copy, and is shown again when the case opens. A
  case left by opening another one stays unlocked, as before (the case list shows it as
  open), until it is locked or Mabillon closes. The local model library may keep its last prompt's
  tokens until the next prompt or until Mabillon closes; read in its source, not measured.
- Affects: privacy
- Status doc: no change
