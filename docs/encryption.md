# Encryption at rest

Mabillon can lock a case's files on the expert's computer with a passphrase. A copied case folder,
a lost laptop, a backup or a synced folder then holds nothing readable without the passphrase or
the case's recovery key.

## What is encrypted

| In the case folder | Encrypted? | How |
|---|---|---|
| `case.db` (every message, call, claim, finding and the audit log) | Yes | SQLCipher 4: AES-256 per page with an HMAC-SHA512 check per page; its journal too |
| `inputs/` (the copies of the imported reports and government document) | Yes | AES-256-GCM in 1 MiB chunks, each chunk authenticated |
| `case.key` (the case's key, wrapped) | Holds no usable key | AES-256-GCM wraps under scrypt-derived keys |
| `case.json` (the case name, when and by whom it was made, the claim order, timeline settings) | No | So the case list can name a locked case. Do not put a client's name in the case name if that matters |
| `case.db.anchors.jsonl` (audit-log entry numbers and hashes, [review-screen.md](review-screen.md#the-audit-log-check)) | No | Holds no case content: entry numbers and hashes only |

Not covered: a report or request letter the expert downloads (saved wherever they choose, as a plain
file), the expert's original evidence files (Mabillon never changes them), anything on screen while
a case is unlocked, and, while a LEAPP output is imported whose database is over 2 GB (or smaller
but too large for the computer's free memory), a plain temporary copy of that database in the
system's temporary folder, removed, best effort, when the import ends (or by a later large import,
if Mabillon was stopped mid-import); its freed disk blocks are not wiped (`docs/ingest/leapp.md`).

The SHA-256 Mabillon records for every imported file is of the plain bytes, so it still matches the
original file and the hash in the report, encrypted or not.

## The passphrase and the recovery key

Each case gets its own random 256-bit key. Mabillon never stores it in the clear: `case.key` holds
it wrapped twice, once under the expert's passphrase and once under a recovery key that Mabillon
shows **once**, when the case is encrypted. Either opens the case.

- Write the recovery key down and keep it away from the computer (paper, or a password manager).
- Changing the passphrase re-wraps the key; nothing is re-encrypted, and the recovery key stays
  the same.
- The key stays at the top of Set up and run until the expert presses "I have written it
  down", and the case cannot be locked from the screen before then. If the case's folder goes
  away first, as when a drive is unplugged, the case is locked, but this key stays in memory to
  be shown again once the folder is back. If Mabillon stops first, the case is marked
  (`recovery_unconfirmed` in `case.json`, no secret in it) and Set up and run says the case may
  have no usable recovery key.
- "Make a new recovery key" (Set up and run, Case file) or `mabillon recovery-key --db
  CASE/case.db --by "expert:Your Name"` replaces it after the passphrase is entered; the old
  recovery key stops opening the case.
- If both the passphrase and the recovery key are lost, nobody can open the case, Mabillon
  included. The original evidence is untouched; the expert's review work in that case is lost.

An unlocked key lives only in the memory of the running Mabillon. Stopping Mabillon (or pressing
"Lock this case now") locks the case. Mabillon also locks it at the case's next page or button once
the case's folder or its key file is no longer where it was, as when a drive is unplugged.

Locking also drops from memory, also when the key file is gone or damaged:

- the index of message text that Quoted messages keeps to look quotes up quickly;
- the copy of the records a running audit keeps to search them (an audit still on a claim finishes
  that claim without keeping a new copy);
- the words of the document and its claims that the checks on a claim's wording had read, and the
  names and identifiers read while Mabillon wrote out what a claim assumes;
- what was typed into a form that was refused, which is kept to show it in the form again; and
- the counts and marks a page had worked out, so that it opens faster the next time.

The library that runs a local model may keep its last prompt until the next one, or until Mabillon
closes. Python cannot promise to wipe memory, so turn on the computer's own disk encryption too
(FileVault on a Mac, BitLocker on Windows).

## New cases

"New case" on the case list has "Encrypt this case (recommended)" ticked. Untick it for a
plain case (for example a synthetic test case). `mabillon demo` cases are synthetic and stay plain.

## Cases made before encryption

Nothing encrypts an existing case on its own: it opens exactly as before, with the same files.
To encrypt one, when no audit is running on it:

- in the browser: open the case, "Set up and run", "Encrypt this case" under **Case file** at the
  bottom, enter a passphrase twice, press "Encrypt this case"; or
- in a terminal: `mabillon encrypt --db ~/Mabillon/cases/<case>/case.db --by "expert:Your Name"`.

Mabillon refuses while an audit is recorded as running, takes the database's write lock, writes
`case.key`, copies the database into an encrypted file and checks it (integrity, every table's
row count, the audit log's hash chain and last hash), encrypts each copied file and reads it
back against its SHA-256, then swaps the encrypted files in and logs `case.encrypt` in the audit
log. It does not change any finding. A large report can take a few minutes.

If it stops part way (a crash, a full disk), the case still opens; Case file says
"Encryption did not finish", and the same step with the same passphrase finishes it. It then
shows a new recovery key, since the first one may never have reached the screen.

The old plain files are replaced, not wiped. On an SSD their blocks can stay readable to
forensic tools until reused; disk encryption covers that.

## Commands

```
mabillon encrypt    --db CASE/case.db --by "expert:Your Name"   # encrypt, or finish encrypting
mabillon passphrase --db CASE/case.db --by "expert:Your Name"   # change the passphrase
```

Every other command on an encrypted case (`audit`, `report`, `verify-log`, ...) asks for the
passphrase or recovery key in the terminal. It is never read from an option or an environment
variable, so it does not end up in shell history.
