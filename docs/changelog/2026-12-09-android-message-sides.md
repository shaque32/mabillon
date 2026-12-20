## 2026-12-09: A received Android message is to the phone's owner; a sent MMS's From is the phone's own account (#307)
- Changed: the v5 accuracy diagnosis (2026-12-08) found that every received Android SMS and MMS
  (1,164 on v5's Android 14 phone) stores no receiver, because ALEAPP never names the phone's own
  line, so the time check held any quoted message from the phone's contacts open, and that a sent
  MMS's From (the phone's own number) was an account tied to no one. Time check 1.3.0 to 1.4.0
  (`core/audit/checks/timing.py`, `owners_messages` in `_common.py`): a message the phone recorded
  as received, with a sender and no stored receiver, is to the phone's owner when the phone's one
  confirmed device_owner stipulation makes one of the claim's two parties its owner and the
  sender is an account of the other party only, as a call naming only the other side has been
  read since #273. Only LEAPP's phone messages (Native Messages on a LEAPP source) are read so;
  another importer's blank receiver is left as it is. A row of unknown direction is never read
  so. A row read as the owner's is judged by its own time and no longer also holds the check
  open as unplaced; any other row with no sender or receiver still holds it open, one-party
  claims included. LEAPP importer 0.4.1 to 0.4.2 (`core/ingest/leapp.py`): a sent MMS's From is
  marked as one of the phone's own accounts, as iLEAPP's Destination Caller ID already is for
  iOS, only when it is a number of 7 digits or more, no message on the phone names that number
  as a party (each SMS's Address in either direction, a received MMS's From, any MMS's To, Cc and
  Bcc, a received Google Messages message's sender and any Google Messages row's Other
  Participant/Conversation Name that is a number or email; compared on the last ten digits, and
  a 7 to 9 digit number matches the end of a longer one, both ways (a From or a party stored
  without its area code); `_native_correspondents`), and the
  phone's sent MMS give at most two such numbers (a dual-SIM phone). If one of those tables
  cannot be read (it may hold records but is missing, refused, or lacks a column the reader
  needs; Claude duet on cb5344a), or a manifest entry for the phone's messages names no table
  and may hold records (Claude duet on 855aeb7), no From is marked. Otherwise it is flagged (`sent_mms_from_not_a_number`,
  `sent_mms_from_is_also_a_correspondent`, `sent_mms_from_more_than_two_numbers`,
  `sent_mms_from_messages_not_read`) and left unmarked. Each From marked is counted as
  `sent_mms_from_read_as_own`, so the coverage shows the owner account was inferred; all five
  have words on the coverage page (`core/ingest/coverage.py`) (Claude review and Grok review on
  fcdd721 and 82d1cbb). No verdict rule,
  prompt, contract or schema changed.
- Where: PR #307 (branch claude/project-thread-6j97yb)
- Verified: new tests in tests/checks/test_unit.py (a received LEAPP phone message with no
  receiver fails the time check on its time, and the same row on another importer's source stays
  open; another sender's row stays out; a row of unknown direction stays open; one party's row
  with no receiver still holds it open) and tests/test_leapp.py (a sent MMS's From has the
  phone's device id, a received one's does not, and a From that is also a receiver or sent the
  phone an MMS is flagged and unmarked; Grok review on fcdd721: a display-name From, the same
  number written two ways, a From that sent the phone an SMS, a group member's number, and
  three different Froms are each left unmarked and flagged, each failing on fcdd721; Grok
  review on 82d1cbb: a From that sent or got a Google Messages message, a short code, and a
  correspondent stored without its area code, each failing on 82d1cbb; every sent MMS flag has
  coverage words; Grok review on 495a8b6: a 7 to 9 digit From beside a party stored with its
  area code (SMS and Google Messages), each failing on 495a8b6, and a message table that cannot
  be read marks no From). Free replay of stored filler answers (no model call),
  recount tool, cloud container, 2026-12-15, against main 87153df: Android 13 and iOS 15
  development phones unchanged; v5 (now development data): no verdict change from the time
  check (V019 moves from check unsettled to code checked, still unproven); on a copy of the
  audited database with the sent MMS account's device set (the importer change, simulated, not
  re-imported: unverified), V160 and V161 Contradicted and V015 Supported (checked), as gold
  says, the same as on main with that copy. 0 false Supported and 0 false Contradicted on all
  three. The first version of this PR also read one party's row with no receiver by its own
  time, which made v5 V020 and V022 Contradicted (gold Contradicted); the Claude review on #307
  showed it could also fail a claim that the party received words they had sent, so that part
  was taken out and V020 and V022 are unproven again. The sent MMS guard changes nothing on v5:
  none of its 9 sent MMS has a From that is a receiver on the row or sent the phone an MMS.
  Replay again on bd3f631 against main 0547d25 (663 claims with X6): 0 verdict moves, 0 false,
  V019 tier only. Claude duet on bd3f631: the time check's direction and Native Messages
  guards each have a test that fails without them (tests/checks/test_unit.py). Claude duet on
  fb295bf: every guard of `owners_messages` that changes what is read (LEAPP source, Native
  Messages, incoming, no receiver stored, both sides resolved to accounts, sender on the other
  side only, one phone per source) has a test that fails when it is removed; the "another
  importer" step now sits in a Native Messages thread, so only the source guard holds it. Three
  are redundant and kept: two sides (the caller passes only two), a message row (a call row has
  no direction) and a set sender (a sender on the other side is set).
  Re-import of v5's Android 14 package with importer 0.4.1 (cloud container, 2026-12-15): no
  Native Messages account is marked as the phone's own, because the phone's own line is listed
  among the receivers of its received MMS, which now counts as a party. So the simulated V160,
  V161 and V015 gains above do not happen with this importer; the time check part stands.
  `make eval` unchanged (case01 model-free 1.00, unreviewed 0.70, hostile PASS, case02
  aggregate 0.90).
  Claude duet on cb5344a (Blocking 1): a messages table it could not read was skipped and the
  From still marked. Three tests (Google Messages without its conversation name or its
  sender, SMS without its type), each failing on cb5344a. Re-import of v5's Android 14 and
  the Android 13 development package (cloud container, 2026-12-17): owner accounts, sent-MMS
  flags and message counts identical to cb5344a.
  Claude duet on 855aeb7 (Needs Shayan, the same class): a manifest entry naming no table
  goes to the tableless list, which `_native_correspondents` never read. It now returns None
  when such an entry may hold records (an SMS, MMS or Google Messages key, or, since e89d864, no
  key at all), so the phone's messages are read in full before any From is marked. Five
  tests (both keys with a count and with none, and a keyless entry), each failing on 855aeb7,
  and a control counted empty. A time-check test for the pass side (a received message inside
  the window passes; a source holding two phones does not read it as to the owner). Re-import
  of v5's Android 14 and the Android 13 development package (2026-12-19): identical to 855aeb7.
  Claude duet on e89d864 (Needs Shayan, the same class): a keyless tableless entry counted only
  in the category of a messages table that has a table, so a Google Messages entry with neither
  key nor table, alone in its category, was skipped. Now any tableless entry with no key that
  may hold records makes `_native_correspondents` return None, whatever its category (the safe
  side); keyed entries are unchanged. One test (a keyless Google Messages entry whose sender is
  the From), failing on e89d864.
- Open: the gains were found on v5's key, so they overstate a fresh set; v6 measures them. A
  received MMS's To list still stores no receiver (the phone's own line is known only from sent
  MMS), so a group MMS is read as to the owner and never as to the other members. A phone whose
  own line appears in any MMS's receiver list (most phones that received an MMS) gets no owner
  account from its sent MMS: the safe side, since a group member's number sits in the same
  columns; telling the two apart is open. A case made under importer 0.4.1 or earlier keeps the old
  accounts until it is re-imported.
- Affects: capabilities (more Android message claims tested); no privacy, performance or
  customer-facing claim change.
- Status doc: pending: in "Other versions (main)", set the time check to 1.4.0 and the LEAPP
  importer to 0.4.2; in the checks row (section 6), add "the time check reads a received
  Android message (LEAPP) with no stored receiver as to the phone's owner by the device_owner
  stipulation".
