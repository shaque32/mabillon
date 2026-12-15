## 2026-12-15: Call import: call kinds keep a call's direction, disagreeing columns leave none (#318)
- Changed: Follow-up to #297 (Grok review notes 1 and 3; overseer). (1) A call kind written
  where a direction may be (Type `Voice`, `Video`, `FaceTime Audio` and similar, a closed list
  `_CALL_KINDS`) is skipped when the direction is read, so it neither states nor contradicts
  one. Under #297 such a Type on an Incoming call left it with no direction, which would strip
  the direction from most calls of an export that writes kinds there. Kinds are not stored yet
  (call kinds wait for contracts/schema 0.10.0, #289); a call stating only its kind still names
  it on the coverage page as a value not read. (2) Direction, Type and Status are now read
  together, so the result never depends on which column holds which value (before, the first
  column stating a direction won): Outgoing beside Incoming or Received disagrees and leaves no
  direction; Outgoing otherwise stays outgoing whatever its status (Outgoing with Missed, in
  either column, is outgoing: the phone placed it); Missed, or Incoming with a missed status,
  stays missed unless a value says it connected (Established, Answered, Connected or Accepted by
  prefix, so 'Established (Wi-Fi)' counts; never 'Answered elsewhere'), which disagrees. Counted
  as `calls_direction_columns_disagree`, the value listed; the coverage line for listed values
  now says they are values Mabillon does not read or that disagree with another column. ufdr-check
  reads both the same way. Cellebrite importer 0.4.2, UFDR 0.4.2, AXIOM 0.3.2, ufdr-check
  0.4.1 (renumbered after #299, which took Cellebrite and UFDR 0.4.1 and AXIOM 0.3.1 for its
  rows digest).
- Where: PR #318
- Verified: tests/test_import_traps.py (21 mapper cases, a kind-only call, one UFDR import plus
  ufdr-check, and every mix of 5 directions, 5 types and 9 statuses imported and checked: 0
  differences; the import and ufdr-check also agree on all 686 mixes of a wider set, scratch run);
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
  columns that disagree leave a call with no direction (Cellebrite importer 0.4.2)."
