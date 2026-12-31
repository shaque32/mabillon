## 2026-12-30: The import check compares every stored record, and two scorers refuse an incomplete run (import check 1.4.6, claim extraction check 1.1.1, validation scorer 1.10.0)
- Changed: the recheck of 2026-12-30 planted 37 faults in stored cases of made-up phones and the
  import check missed those in threads, record states, attachments, embedded messages and the
  phone's own accounts, and any fault outside its sample of 300. It now compares every stored
  record on every field, those included (`eval/validation/import_whole.py`, new), beside the
  seeded sample. Of two records under one model id that say different things it now expects both,
  the second flagged and listed with the first, as the importer has done since UFDR 0.5.5
  (docs/ingest/ufdr.md); bar I1 fails when either is missing. Its rules
  now also read a plain `Label` and `ForwardedMessageData`, and the names LEAPP's app chats write.
  Record types the importer does not read are now counted, and so is a thread that the import
  titles by the phone's own number: one whose first record is an MMS the phone sent. The claim extraction check passes no
  fresh-document bar when the run lacks a document it was asked for (`run.json` now names them) or
  one the gold folder holds; before, it passed on the documents it had. A grade that is not true
  or false is refused; the text "no" counted as a yes. The validation scorer refuses pass 1 as its
  own repeat: compared with itself, a run always passes bar 6. No bar's threshold and no mark
  changes.
- Where: PR #418
- Verified: 2026-12-31, on main 28a7be22 (#410 and #412 in) with this change, cloud container
  (4 cores, 15 GB), $0:
  all 37 planted faults are caught and the clean cases pass. tests/test_import_whole.py plants 35
  on a UFDR and more on ALEAPP and iLEAPP output, and changes one row in every stored column of
  the record tables in turn: each change fails the check. So does a new row added to any of them, at
  a record's place, at none, or under another source, and any row in a table no import writes. The check then ran on the five
  public phones it may read (Android 12, 13 and 14, iOS 15 and 17): all pass, 5,030 messages, 3,178
  calls and 1,168 contacts compared on every field, 0 wrong. These are development phones, not a
  measure of a new one. On 3,690 small made-up phones with random records, all but one passed; the
  one is a person written twice as sender in a chat that names its members by name alone, where
  the import keeps that person as a receiver too (docs/ingest/sides.md says it should not).
- Open: the phone's own row (model, system version, time zone) and what the coverage record says
  are not compared field by field.
  import_rules.py and leapp_rules.py restate the importer's documented mapping, so one misreading
  can still sit on both sides; the hand read stays the check on that. An account the
  file marks the owner's only inside a forward's original is counted, not judged. No public phone
  has two records under one id, so that rule is tested on made-up packages alone. Not a scored
  run.
- Affects: none (evaluation only)
- Status doc: pending: in the version list, import check becomes 1.4.6 (every stored record
  compared, not only the sample), the validation scorer 1.10.0 (refuses pass 1 as its own repeat),
  and where section 7 names the claim extraction check, add "1.1.1: a run that lacks a document
  passes no fresh bar".
