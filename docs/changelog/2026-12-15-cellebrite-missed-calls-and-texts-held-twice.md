## 2026-12-15: Cellebrite import: missed and declined calls, phone texts held twice (#297)
- Changed: Two import traps found on the three public Cellebrite Reader 7.48 test-phone
  packages (Hickman Android 12, Android 13, iOS 15.3.1) are fixed. (1) A call written as
  Direction Incoming with Status Missed, Rejected or NotEstablishedUnknownReason imported as an
  answered incoming call. It now imports as missed, as LEAPP already reads Android types 3 and 5
  (shared mapper, so Excel and AXIOM imports read it the same way; an outgoing call stays
  outgoing; an incoming call marked Blocked, Voicemail or Answered elsewhere has no direction,
  as in LEAPP; `Rejected` or `Declined` with no Incoming direction stays unmapped, since it
  could be an outgoing call the other side declined). An incoming call whose other columns say
  anything not on a short connected list (Incoming, Received, Established, Answered, Connected,
  Accepted), such as Unknown, Cancelled, Busy or Type Outgoing, has no direction either and is
  counted (`incoming_calls_status_not_read`, value listed as unread), so an unknown status never
  reads as a connected call (Grok review on c13f4b8; ufdr-check reads it the same way). (2) A phone text held twice in one UFDR
  (Google Messages' copy of a message-store row; the same message GUID in two iOS chats) imported
  as two messages, and when the two copies' text differed (the store's MMS emoji written `????`)
  the count check did not see them as look-alikes. A copy that says the same (sender and
  recipients, direction, text, attachments, time within 2 s, deleted state; neither carved,
  low-confidence or forwarded) is now imported once, with every copy's locator listed
  (`ufdr.held_twice`) and taken back out of the counters, flag counts and accounts (an
  account only a dropped copy named is not stored, and an account only a dropped copy marked
  as the phone owner's stays a non-owner); each such message is kept or dropped before the next
  is mapped; a third copy is held twice too; a chat left
  with only copies is flagged. One that may be the same message but says something else, or the same in another
  record state, is imported, flagged `may_be_held_twice` and listed in `numbered_copy_records`, so a count
  over it never passes; so is one with an attachment that names no file and no name. On the
  phone's own messaging a phone number matches by all its digits (the 1 dropped only from a number
  written +1 and ten digits); another app's user id matches only exactly. `mabillon ufdr-check` reads
  call Type and Status on its own and checks each listed copy against the message kept (app
  with the chat's Source, id within its conversation unless a GUID or content:// row, attachment names
  as the importer resolves them, MIME types and file bytes hashed from the package; sender and
  every recipient by the import's own rule; an SMS row only with an SMS copy and an MMS row with
  an MMS one; a match with no id only within one chat; Received and Dialed read as Incoming and
  Outgoing); a listed
  copy that is not in the package or was imported after all is a difference, so 0 differences
  means every listed entry was checked. A call that names no party at all (iOS 15: one
  Teams call) is now counted on the coverage page (`calls_with_no_party`), next to calls naming
  a party with no side (`calls_party_unattributed`: Android 13 38, Android 12 9 voicemail
  calls); both stay with no side, never a guessed one. Cellebrite importer 0.4.0, UFDR importer 0.4.0,
  AXIOM importer 0.3.0, ufdr-check 0.4.0. Plan: baker/plans/ingestion-solid.md (project files).
- Where: PR #297
- Verified: Public packages, cloud container 2026-12-15: Android 13, 63 of 101 phone calls now
  missed (33 Missed, 30 Rejected), 4 with Status Unknown now no direction, 159 texts imported once, 36 flagged; Android 12, 14 calls
  missed, 1 Unknown status now no direction, 6 once, 3 flagged; iOS 15.3.1, 10 calls missed, 0 once, 38 flagged (its 30 two-chat
  copies are `Unknown` in one chat and `Intact` in the other, so both stay and counts over them
  stay open). `ufdr-check` 0.4.0:
  0 differences on all three (every held copy verified, call direction compared with 0
  differences). Free replay of the stored Android 13 (v4, 150 claims) and iOS 15 (106 claims)
  runs on records patched to the new import: verdicts unchanged, 0 false Supported, 0 false
  Contradicted; 9 claims cite fewer copy rows, same outcomes. `make eval` unchanged (case01
  model-free 1.00, unreviewed 0.70, hostile pass, case02 aggregate 0.90, 0 false supported).
  tests/test_import_traps.py (65 tests; the trap tests fail on main), ingest suites pass.
  Call length: an absent length is stored NULL, never 0, in every importer (tests); Android
  12/13 Reader writes no Duration on Missed and Rejected rows (NULL), iOS 15 writes 00:00:00 (0).
- Open: Not compared with Cellebrite Reader's own counts (gate 5a still waived). Google
  Messages' conversation-start rows (an empty text, no sender, direction unknown; Android 13:
  65) still import as messages. Voicemail still imports with direction unknown and iMessage vs
  SMS is not kept (both wait for contracts/schema 0.10.0, #289). One number written two ways
  (`+19198887386`, `9198887386`) is still two accounts; only the copy match treats them as one.
  Untested on any Excel or AXIOM export with these call statuses (no such sample).
- Affects: capabilities (UFDR, Excel and AXIOM call direction; UFDR message counts);
  performance (UFDR import keeps one small entry per SMS, MMS or GUID/content:// message for the
  whole import, and maps each such message on its own: memory and time unmeasured, to be
  measured by the I6 run); none on privacy or customer-facing claims.
- Status doc: pending: in the import section, add "An incoming call the export marks missed,
  declined or never connected imports as missed (Cellebrite importer 0.4.0, as LEAPP). A phone
  text a UFDR holds twice (Google Messages' copy, the same message id in two chats) is imported
  once, every copy listed; one that may be a copy but differs is flagged and holds a count open
  (UFDR importer 0.4.0, measured on the three public Reader 7.48 packages)."
