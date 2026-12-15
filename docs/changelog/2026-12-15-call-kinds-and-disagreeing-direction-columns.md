## 2026-12-15: Call import: call kinds keep a call's direction, disagreeing columns leave none
- Changed: Follow-up to #297 (Grok review notes 1 and 3; overseer). (1) A call kind written
  where a direction may be (Type `Voice`, `Video`, `FaceTime Audio` and similar, a closed list
  `_CALL_KINDS`) is skipped when the direction is read, so it neither states nor contradicts
  one. Under #297 such a Type on an Incoming call left it with no direction, which would strip
  the direction from most calls of an export that writes kinds there. Kinds are not stored yet
  (call kinds wait for contracts/schema 0.10.0, #289). (2) Direction columns that disagree now
  leave the call with no direction instead of the first column winning (behavior on main
  before #297): an Outgoing call whose Type or Status says Incoming or Received, and a Missed
  call whose Type or Status says Outgoing, Established, Answered, Connected or Accepted. An
  Outgoing call with Status Missed stays outgoing (the phone placed it). Counted as
  `calls_direction_columns_disagree`, the value listed; the coverage line for listed values now
  says they are values Mabillon does not read or that disagree with another column. ufdr-check
  reads both the same way. Cellebrite importer 0.4.1, UFDR 0.4.1, AXIOM 0.3.1, ufdr-check 0.4.1.
- Where: branch claude/project-thread-jc9qvd (PR opens after #297 merges)
- Verified: tests/test_import_traps.py (12 mapper cases, one UFDR import plus ufdr-check);
  importer suites pass. Public Reader 7.48 packages (Android 12, Android 13, iOS 15.3.1): calls
  by direction unchanged (Android 12 incoming 25, outgoing 29, missed 14, unknown 10; Android 13
  26, 33, 63, 42; iOS 98, 103, 10, 1), every stored row of calls, messages, accounts,
  recipients, threads, attachments and contacts identical before and after (SHA-256 of the
  sorted rows), so the plain-reader accounting is unchanged; ufdr-check 0 differences on all
  three. These packages write no call kind and no disagreeing columns.
- Open: The kind list is a closed guess from export documentation, not from a real export with
  kinds (none available); an unlisted kind word on an Incoming call still leaves it with no
  direction (fails closed).
- Affects: capabilities (UFDR, Excel and AXIOM call direction); none on privacy, performance or
  customer-facing claims.
- Status doc: pending: in the import section, after the #297 sentence on missed calls, add "A
  call kind written in Type (Voice, Video) does not change a call's direction, and direction
  columns that disagree leave a call with no direction (Cellebrite importer 0.4.1)."
