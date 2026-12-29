## 2026-12-25: a blank cell in Samsung's zone change log is not another zone
- Changed: the LEAPP importer (0.4.5) reads a blank cell of Samsung Digital Wellbeing's zone
  change log (ALEAPP `samsung_wellbeing_timezone`, ed1b63d, which splits "prevTimezone( ),
  newTimezone( ..)" into an empty Previous Timezone) as naming no zone (`leapp.BLANK_CELL`),
  not as a value not read: a log whose non-blank cells all hold one valid zone names that zone,
  and a log row whose only name is the tables' one zone cuts no span. A log table that lacks one of
  its columns (missing, renamed, or in another case) is refused and listed as not read, as a zone
  table is, never read as blank cells (review of #394). A cell that is not a valid
  zone name, or two different names, still set no zone. v6 amendment 8, signed by Arsh
  2026-12-25 07:49Z (card cmsg_01Tcd6eEyYCVzMTtqNQCETjW48aTxQyZKGGimyuEkbyAcx). Before the final
  freeze and before any result, the importer was changed so that a blank cell in Samsung's zone
  change log is not read as a second zone. The case was first noted during a held-out data check.
- Where: PR #394
- Verified: built from ALEAPP's public source (query and columns only) and made-up tables. New
  tests in tests/test_leapp.py (blank as NULL, "" and spaces; blank cells and one zone; two names
  or a value not read beside a blank still set no zone) and tests/test_zone_sources.py (a blank
  beside a zone table is no change; beside another zone it still cuts). The fails-closed case
  with one zone and a missing cell now sets that zone, as signed. The development phones
  (baker/validation/v5/dev-leapp a13.zip and ios15.zip) import identically to main, every table
  and the coverage payload (import time aside). 912 zone, LEAPP, timeline, ingest and changelog
  tests pass; ruff clean.
- Open: none known.
- Affects: capabilities (a Samsung phone whose zone log has blank cells can get its one zone)
- Status doc: pending: section "Importers (main)", LEAPP entry: change `leapp` 0.4.4 to 0.4.5
  (add "0.4.5 a blank cell in Samsung's zone change log is not another zone (v6 amendment 8)"
  to its version list).
