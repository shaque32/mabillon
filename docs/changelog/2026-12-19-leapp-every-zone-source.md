## 2026-12-19: LEAPP import reads every zone source of the pinned parsers (#PR)
- Changed: the LEAPP importer (0.3.3) reads the phone's zone from every artifact of the pinned
  ALEAPP (ed1b63d) and iLEAPP (fb05694) parsers that records it, not only powerlog, the App
  Store property and battery usage: iLEAPP Biome Device.TimeZone, ALEAPP Device Health Services
  (Turbo_Battery, Turbo_Bluetooth) and a bug report's zone at the report's time. A powerlog name
  beside a stated offset that zone does not have at that time is a clash: the phone gets no
  zone and an attention item lists it. Each table's zones are kept in time order
  (`leapp.device.zone_runs`) for the travelling-phone reader that follows. Look-alike zones
  (weather, world clock, calendar, app accounts) are never read. Why: Arsh asked that the import
  learn every zone source (2026-12-19).
- Where: branch claude/project-thread-igghd5 (holds until the validation-v6 tag)
- Verified: tests/test_zone_sources.py (11 synthetic LAVA cases: each new source, disagreement,
  bug report with no zone, offset clash, runs); tests/test_leapp.py, test_zone_same_clock.py,
  test_validation_run.py unchanged and passing. Not run on any real LEAPP output: the new tables'
  value forms come from parser code only (unverified on real phones).
- Open: Device Health Services' Timezone text form is not stated by its parser; if a real phone
  writes an offset or another form there, that phone now gets no zone (a value this reader
  cannot read), never a wrong one. The phone still gets one zone or none; reading a phone that
  changed zone by the time of each record is the next PR (plan baker/plans/zones-and-copies.md).
- Affects: capabilities (more phones get their recorded zone; a clashing phone gets none)
- Status doc: pending: section "Importers (main)", LEAPP entry: change `leapp` 0.3.2 to 0.3.3
  (add "0.3.3 #PR" to its version list) and after "the Android zone is read from ALEAPP battery
  usage v4 and v9" add "; since 0.3.3 also from iLEAPP Biome Device.TimeZone, ALEAPP Device
  Health Services battery tables and a bug report's zone, and a powerlog name whose stated
  offset it lacks sets no zone (#PR)".
