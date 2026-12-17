## 2026-12-16: Import check, LEAPP field sample on the phone's own tables (eval only)
- Changed: `eval/validation/import_check.py` 1.1.0 adds bar I2 for LEAPP zips, on the phone's
  own tables only: iLEAPP `sms`, `callHistory`, `addressBook`; ALEAPP `get_sms_mms`,
  `get_sms_mms_mms`, `get_googleMessages`, `get_calllog`, `contacts`. New
  `eval/validation/leapp_rules.py` works out what each record should store (locator, party,
  direction, time with raw value and offset, text byte for byte, app, call length with NULL and
  0 kept apart, contact name and identifiers) from the LAVA rows, restating
  docs/ingest/leapp.md; it reads the database with sqlite3 through `dump_lava.py` and imports
  nothing from core/. The sample is drawn per kind from those records with the seed rule UFDRs
  use (`--seed-commit` is now required for LEAPP too), written to `sample.json` before any
  stored row is read, and walked until 300 per kind are compared; a Google Messages message the
  importer skipped as a copy and whose pair the plain rows confirm is checked as not stored. I1
  gains a by-locator check for those tables (every record worked out is stored under its own
  locator, nothing else from them is; a table lacking a column the importer needs stores none).
  The verdict always reads "LEAPP I2: phone tables only" and lists every other table that
  stored records, with counts per kind; `pass` stays None and the result holds
  `i2.phone_tables_pass`, so it never reads as a plain I2 pass. The UFDR walk is shared and
  unchanged. `IMPORT_CHECK_RUN.md` names the LEAPP zips (v5 a14.zip, ios17.zip) with hashes, the
  seed (this PR's merge commit) and a 30-record hand read from the LAVA database.
- Where: branch claude/project-thread-jc9qvd (PR to be opened)
- Verified: tests/test_import_check.py on synthetic LAVA only (eval/synthetic/leapp.py): a clean
  Android and iOS import pass with every field checked, including an unread time, an unknown
  SMS direction, an MSG ID that is empty, an MMS with To, Cc and Bcc and an
  insert-address-token sender, a Google Messages copy, a message to a display name, unknown
  direction, another app's call, a call with no package, a length that is no digits, a missed
  call with no length, contacts with no number, iOS rows with no direction or no own line,
  FaceTime and another provider's calls; 10 planted faults (text, direction, a length stored as
  0, a side on another app's call, the raw time mark, call app, contact identifier, the iOS
  attachment mark, a FaceTime app, a received message given a receiver) are each caught, as are
  a dropped record and a stored copy (I1 and I2), a table without a needed column, and the walk
  stops at n. The 51 UFDR tests still pass. Not run on any public, held-out or sealed package:
  the scored run is a fresh session's, on the merged commit.
- Open: the app chat and call tables (CHAT_SPECS, CALL_SPECS) are not sampled; the next LEAPP
  PR adds them and its own scored run samples the phone's own tables again. Attachment names,
  chats and call kind are not compared (as for UFDRs). The rules were written by the importer's
  author (common-mode limit), hence the hand read. Checker memory on ios17.zip is unmeasured.
- Affects: none on capabilities, privacy, performance or customer-facing claims (eval code;
  writes only to the out folder given).
- Status doc: no change
