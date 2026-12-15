## 2026-12-15: Import check for bars I1, I2 and I6 (eval only)
- Changed: New `eval/validation/import_check.py` (1.0.0) checks, on one public package, whether
  the importer stored what the package holds (baker/plans/validation-master.md, part 1). I1:
  per record type, the plain reader's count equals the records the importer read, every one read
  is stored or listed with a reason this check explains (a repeated model id, found here from
  the plain rows; a message held twice, each listed copy checked: same text byte for byte, times
  within 2 s, copy not stored, kept message stored), and the stored rows equal the import's row
  digest (`import.rows`, #299), every logged table hashing as logged. I2: a seeded sample fixed
  before any run, `N_PER_KIND = 300` records each of messages, calls and contacts (all when
  fewer), `SEED = 20261215`, drawn from the plain rows before any stored row is read
  (`sample.json`), each compared on `FIELDS`: party, direction, time (UTC, offset and raw),
  text (byte-equal), app and source_ref (calls also duration, NULL and 0 kept apart; contacts
  name and identifiers). The expected values come from new `import_rules.py`, which restates the
  documented mapping and imports nothing from core/; a value it cannot work out from the record
  alone is counted as not checked, never as right. 0 wrong passes. I6: the import runs in its own
  process, timed, with its peak memory from the operating system and the machine's memory
  recorded. LEAPP packages get I1 (score_leapp's bar 8 per LAVA table plus the row digest) and
  I6; the LEAPP field sample is a later PR. `dump_ufdr.py` rows gain `locator`, `order`, `fields`
  and `models` (additive; existing keys unchanged). Service and call kind join FIELDS after
  contracts 0.10.0 (#289) lands; the result names importer and checker versions.
- Where: branch claude/project-thread-jc9qvd (PR number to follow)
- Verified: tests/test_import_check.py on synthetic packages only (case01, Reader 7.48-shaped
  related copies, and a trap package: held twice, repeated ids, chat-only Source, recipients
  from participants, owner-flag direction, SMS and MMS counterparts, a time without offset, no
  time, a carriage return, characters past ASCII, call columns together, no Duration against
  00:00:00, picture entry and repeated number): clean imports pass with 0 not checked on the trap
  package; 13 values planted in stored rows, a dropped call, a held-twice copy stored anyway, a
  misstated count and two importer faults (a stripped body, a shifted UTC time) its own digest
  agrees with are each caught. Not run on any public, held-out or sealed package: the scored run
  is a fresh session's, on the merged commit.
- Open: LEAPP I2 (field sample) not built. The rules leave a message's direction not checked
  when only another record or a UserAccount says who the owner is. Time forms other than ISO
  8601 are not checked.
- Affects: none on capabilities, privacy, performance or customer-facing claims (eval code;
  writes only to the out folder given).
- Status doc: no change
