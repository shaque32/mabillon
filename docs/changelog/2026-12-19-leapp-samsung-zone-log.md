## 2026-12-19: LEAPP: Samsung Digital Wellbeing's zone change log gives a phone's zone (#337)
- Changed: LEAPP importer 0.3.3. An ALEAPP output whose zone tables (`get_battery_usage_v4`,
  `get_battery_usage_v9`) recorded no zone value now reads `samsung_wellbeing_timezone`
  (ALEAPP `scripts/artifacts/swellbeing.py` at ed1b63d: Timestamp, Previous Timezone, New
  Timezone, from Samsung Digital Wellbeing's dwbCommon.db Logging rows) and sets the phone's
  zone only when every value in both columns over every row is one zone name the standard
  library knows. It fails closed: an empty log, a missing or unknown value, or two zones
  anywhere sets no zone. An empty log keeps the attention item a phone with no zone gets
  today; a log that was read but set no zone because of its values gets its own attention item
  instead (`leapp_zone_change_log_not_used`: the table, the zone names read, how many values
  were missing or unknown; payload `leapp.device.zone_change_log`, never in `zones_seen`). That
  item was added after the Claude review on #337 and changes no stored zone. A phone whose
  zone tables recorded any value never reads the log, and the log never feeds the several-names
  check (`_one_clock`). No other zone source, no multi-zone support. This change followed a
  held-out data-gate failure in the v6 validation, before any v6 claim was written, per
  amendment 3 to the signed v6 plan (approved by Arsh 2026-12-19 08:30Z). It was built only from
  ALEAPP's public source and a synthetic fixture; no held-out package was opened.
- Where: PR #337 (branch claude/project-thread-tuili6)
- Verified: tests/test_leapp.py: a log naming one zone sets it (fails on main, where the table
  is not read); empty, two zones in one row, two across rows, a value that is not a zone name,
  and a missing value each set no zone, the empty log with `leapp_no_timezone` and the others with
  `leapp_zone_change_log_not_used` (zones_seen and zones_not_read empty, as with no log);
  Asia/Calcutta beside Asia/Kolkata (one clock, two names) sets no zone; a phone with a battery-table
  zone keeps it and its `zones_seen` with or without a log naming another zone, and one with an
  unreadable battery value stays unset; iLEAPP never reads the log. Dev A13 LEAPP (v5 dev-leapp
  a13.zip) re-imported on main 25de613 and here: every stored table identical, zone
  America/New_York both, audit payloads identical but the importer version (so the audit hash
  chain differs only through it). The overseer re-imported the Android 14 package (v5 a14.zip)
  on main 25de613 and on this change, digests only: every table the same but import time, the
  audit hash chain and the importer version, zone set and the same on both
  (baker/validation/overseer-checks/samsung-zone-2026-12-19/README.md in project files).
- Open: the Samsung table's values are read as ALEAPP writes them; the zone names Samsung logs
  are not checked against a real package here. A phone that changed zones gets none, as before
  (multi-zone support is a later thread's work). Version: #289, #307 and the read-twice PR also
  bump the LEAPP importer; the later lander renumbers.
- Affects: capabilities (a Samsung Android phone with no battery-table zone can get its zone)
- Status doc: pending: in "Formats" replace "iLEAPP and ALEAPP output `leapp` 0.3.2
  (`core/ingest/leapp.py`; 0.1.0 #264, 0.2.0 #268, 0.3.0 #274, 0.3.1 #297, 0.3.2 #299)" with
  "iLEAPP and ALEAPP output `leapp` 0.3.3 (`core/ingest/leapp.py`; 0.1.0 #264, 0.2.0 #268, 0.3.0
  #274, 0.3.1 #297, 0.3.2 #299, 0.3.3 #337: an ALEAPP phone with no battery-table zone takes it
  from Samsung Digital Wellbeing's zone change log when that log names one zone only)".
