## 2026-12-29: Locking a case clears its text from memory when its key file is damaged (#402)
- Changed: locking an encrypted case whose `case.key` is damaged or cannot be read raised an error
  before the case's text was dropped from memory (the Selection tab's index of messages, and the
  records a running audit holds). Its text is now dropped first and the error still raised
  (`core/encryption.py`, `lock`). One part that fails to drop its text no longer stops the next.
- Where: PR #402
- Verified: new tests with a damaged and an unreadable `case.key` check that the key, the Selection
  index and the audit's records are gone, and that a running audit keeps no new copy; they fail
  without the fix.
- Open: nothing known.
- Affects: privacy
- Status doc: no change
