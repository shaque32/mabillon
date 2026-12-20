## 2026-12-15: Import check for bars I1, I2 and I6 (eval only, #319)
- Changed: New `eval/validation/import_check.py` (1.0.0) checks, on one public package, whether
  the importer stored what the package holds (baker/plans/validation-master.md, part 1). I1:
  per record type, the plain reader's count equals the records the importer read, every one read
  is stored or listed with a reason this check explains (a repeated model id, found here from
  the plain rows; a message held twice, each listed copy checked against the message kept: text
  byte for byte, app, sender, recipients, direction, attachment names, record state, times
  within 2 s; copy not stored, kept one stored), every plain record but those is stored under its
  own locator and nothing else is (messages embedded in a kept message, stored as
  `/Embedded[n]` rows, included), the phone's UserAccount records are read, imported or skipped
  only for having no identifier, and the stored rows equal the import's row
  digest (`import.rows`, #299), every logged table hashing as logged. I2: each kind's records in
  a seeded order drawn from the plain rows and written to `sample.json` before any stored row is
  read, walked until `N_PER_KIND = 300` messages, calls and contacts are compared (all when
  fewer) on `FIELDS`: party, direction, time (UTC, offset and raw), text (byte-equal), app and
  source_ref (calls also duration, NULL and 0 kept apart; contacts name and identifiers). Per
  kind and field the result gives checked, right, wrong and not checked; a field is met only
  when checked on every record compared with 0 wrong. Expected values come from new
  `import_rules.py`, which restates the documented mapping and imports nothing from core/; it
  reads the phone's own accounts from the plain rows (UserAccount records and IsPhoneOwner
  parties), so message direction is always checked. The scored seed is the first 8 hex digits
  of the checker's merge commit (`--seed-commit`); `TEST_SEED` is for tests. The result names
  the common-mode limit (the rules were written by the importer's author), and
  `eval/validation/IMPORT_CHECK_RUN.md` has a person read 30 sampled records per package straight
  from report.xml. I6: the import runs first in its own process, timed, with its peak memory
  from the operating system and the machine's memory recorded. LEAPP zips get I1 (score_leapp's
  bar 8 per LAVA table plus the row digest) and I6, with the verdict "I2 not run (UFDR only)";
  the LEAPP field sample is the next PR. With `--import-check`, `dump_ufdr.py` chooses records as
  the importer does (a model right under decodedData's modelType, typed by it when it has none;
  a chat's messages from any messages field or any field holding message models) and its rows
  gain `locator`, `order`, `fields`, `models` and `embedded`. Without the flag it writes exactly
  the rows it wrote before (checked byte for byte against d3acf22 on synthetic packages), so the
  validation keys and the Hickman scorer read what they read before; it also writes a new
  `accounts.jsonl` either way. Direction words
  are read past zero-width marks, as the importer reads them. Service and call kind join FIELDS after contracts 0.10.0 (#289) lands; the result names importer and
  checker versions.
- Where: main (#319, merged 2026-12-16)
- Verified: tests/test_import_check.py on synthetic packages only (case01, Reader 7.48-shaped
  related copies, and a trap package: held twice, repeated ids, chat-only Source, recipients
  from participants, owner by flag and by UserAccount only, a message Type that is not its
  direction, SMS and MMS counterparts, a time without offset, no time, a carriage return,
  characters past ASCII, call columns together, no Duration against 00:00:00, picture entry and
  repeated number): clean imports pass with nothing left unchecked; 13 values planted in stored
  rows, a thread app, a dropped call, a held-twice copy stored anyway, a copy dropped with another
  sender, a misstated count, an embedded row dropped or misplaced, a misfiled account skip, a
  malformed stored time or contact id (counted wrong, never a crash) and two importer faults its own digest agrees with (a stripped body,
  a shifted UTC time) are each caught; a time the rules cannot read leaves the field not met. Not
  run on any public, held-out or sealed package: the scored run is a fresh session's, on the
  merged commit.
- Open: LEAPP I2 (field sample) not built. Message direction is strict when stated, or when the
  owner is one the importer has met by then (UserAccount, this record's marks, an earlier
  record's sender, recipient, caller or callee); when only a mark elsewhere could name a side
  the owner (later in the file, a name-only party, an embedded original), each direction it
  allows is accepted and counted (`direction_owner_only_named_elsewhere`, weakly checked). A time that
  is no real date is not checked (the field then not met). If the plain reader fails (any
  error, a missing interpreter included; LEAPP too), the result keeps I6 and says I1 and I2 were not run. The UFDR importer refuses a package with a record
  model that has no type attribute (its two reads count it differently): safe (nothing
  stored), for a later importer PR. Time forms other than ISO 8601 are not checked
  (the field is then not met). The held-twice check does not re-read forwarded or carved marks.
  The plain rows stay in their files (the checker holds each record's locator, place and ids,
  and reads whole rows only for the sample and the held-twice pairs); the checker's own peak
  memory is recorded beside I6. Its peak on the largest public package is unmeasured.
- Affects: none on capabilities, privacy, performance or customer-facing claims (eval code;
  writes only to the out folder given).
- Status doc: no change
