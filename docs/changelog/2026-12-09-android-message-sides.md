## 2026-12-09: A received Android message is to the phone's owner; a sent MMS's From is the phone's own account
- Changed: the v5 accuracy diagnosis (2026-12-08) found that every received Android SMS and MMS
  (1,164 on v5's Android 14 phone) stores no receiver, because ALEAPP never names the phone's own
  line, so the time check held any quoted message from the phone's contacts open, and that a sent
  MMS's From (the phone's own number) was an account tied to no one. Time check 1.2.0 to 1.3.0
  (`core/audit/checks/timing.py`, `owners_messages` in `_common.py`): a message the phone recorded
  as received, with a sender and no stored receiver, is to the phone's owner when the phone's one
  confirmed device_owner stipulation makes one of the claim's two parties its owner and the
  sender is an account of the other party only, as a call naming only the other side has been
  read since #273. A row of unknown direction is never read so. A row already placed between the
  parties is judged by its own time and no longer also holds the check open as unplaced (with
  one party named, that party's own row with the words decides). LEAPP importer 0.3.0 to 0.4.0
  (`core/ingest/leapp.py`): a sent MMS's From is marked as one of the phone's own accounts, as
  iLEAPP's Destination Caller ID already is for iOS. No verdict rule, prompt, contract or schema
  changed.
- Where: local only (built as a patch while #287 is open; opened as its own PR after #287
  merges)
- Verified: new tests in tests/checks/test_unit.py (a received message with no receiver fails
  the time check on its time; another sender's row stays out; a row of unknown direction stays
  open; one party's own row decides) and tests/test_leapp.py (a sent MMS's From has the phone's
  device id, a received one's does not). Free replay of stored filler answers (no model call),
  recount tool, on top of #287: v5 held-out phones (now development data) 63 to 68 of 150
  (V020, V022, V160, V161 now Contradicted and V015 Supported (checked), as gold says; the
  importer change simulated on a copy of the audited database by setting the sent MMS account's
  device, since re-import needs the ALEAPP output); Android 13 and iOS 15 development phones
  unchanged; 0 false Supported and 0 false Contradicted on all three. `make eval` unchanged
  (case01 model-free 1.00, unreviewed 0.70, hostile PASS, case02 aggregate 0.90).
- Open: the gains were found on v5's key, so they overstate a fresh set; v6 measures them. A
  received MMS's To list still stores no receiver (the phone's own line is known only from sent
  MMS), so a group MMS is read as to the owner and never as to the other members. A case made
  under importer 0.3.0 keeps the old accounts until it is re-imported.
- Affects: capabilities (more Android message claims tested); no privacy, performance or
  customer-facing claim change.
- Status doc: pending: in "Other versions (main)", set the time check to 1.3.0 and the LEAPP
  importer to 0.4.0; in the checks row (section 6), add "a received Android message with no
  stored receiver is read as to the phone's owner by the device_owner stipulation".
