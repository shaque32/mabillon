## 2026-12-19: LEAPP import reads every zone source of the pinned parsers (#336)
- Changed: the LEAPP importer (0.4.4) reads the phone's zone from every artifact of the pinned
  ALEAPP (ed1b63d) and iLEAPP (fb05694) parsers that records it, not only powerlog, the App
  Store property and battery usage: iLEAPP Biome Device.TimeZone, ALEAPP Device Health Services
  (Turbo_Battery, Turbo_Bluetooth) and a bug report's zone at the report's time; iLEAPP
  diagnostics logd "Time zone changed" lines cut spans and leave even a one-name phone with no
  one zone (it may have moved to a zone no table names); an undated change line gives no spans. A powerlog row on the log's
  uncorrected clock (no time-offset entry) is undated. Samsung's zone change log (#337, 0.3.3)
  now gives no zone when a zone table could not be read or a zone change was logged (kept with
  why), and beside zones the tables recorded its rows of any other zone are changes that cut the
  spans and leave no one zone (before, a phone with table zones never read the log). An undated
  name gives no spans unless it is the one zone every dated record names. A bug report's "none"
  zone reads the report's own getprop persist.sys.timezone value when it has one, else counts as
  a value not read (no zone); a zone found
  only in bug reports never sets the zone alone. A powerlog row written on the system's
  zone-change notification is a change (cut, no one zone). A phone the
  import found to have changed zone (it has `zone_spans`) takes no zone from the expert: the
  case screen offers none and says why, `set_device_zone` refuses it, a zone given before is not
  read (`core.zones.given_zones`) but named: the case screen says "The zone <zone> that <who>
  gave on <when> is set aside and not read" and the report's Limitations lists it with who gave
  it, when and why (`core.zones.set_aside_zones`, report 0.45.3; Claude duet on #336). The
  timeline, on the screen and in the report, says such a phone "recorded more than one time
  zone or a change of zone, so its times are not placed in one zone and its records are not compared here" instead
  of the untrue "does not state its time zone" (fidelity thread on #336). A claim
  timed on that phone stays untested with the reason "the phone recorded more than one time zone
  or a change of zone ..." (filler `_phone_zone`); a claim that names no phone, in a case of
  several phones, is asked to name the phone instead. Before, one given zone was read at every instant: on a synthetic phone that
  moved from New York to Los Angeles on the claim's day, "at about 9:15 p.m." was read as 9:15
  p.m. New York and took the 6:15 p.m. Los Angeles call (overseer ask, 2026-12-24). A case
  that held such a given zone reads differently now, so its earlier verdicts and bundles may
  not repeat. A powerlog name
  beside a stated offset that zone does not have at that time is a clash: the phone gets no
  zone and an attention item lists it. Each table's zones are kept in time order
  (`leapp.device.zone_runs`). A phone with no one zone gets `leapp.device.zone_spans`: the
  spans of time its dated zone records show it kept one zone, with every change instant it did
  not record left unknown, and nothing known before its first or after its last record
  (`core.zones.zone_spans`); `core.zones.zone_reader` answers a phone's zone at an instant
  (one recorded zone, else its span's zone or None, else the expert's). Look-alike zones
  (weather, world clock, calendar, app accounts) are never read. Why: Arsh asked that the import
  learn every zone source (2026-12-19).
- Fixed in review of #364 and #388: a phone whose two or more zone names keep one UTC offset at
  every instant of its records (Asia/Calcutta and Asia/Kolkata), with no change logged, no longer
  counts as one that changed zone when a value, table or offset could not be used: no spans, an
  expert may give its zone as on main, and the unread value stays listed on the coverage page
  (`leapp.names_one_clock`). Names that differ at any record still count as a change. Bug
  reports with an empty Source File no longer share one recorded zone property, and a Samsung
  log that agrees with the tables' one zone adds its rows and dates to that zone's line.
- Where: PR #336 (merges after #369)
- Verified: tests/test_zone_sources.py (synthetic LAVA cases: each new source, disagreement,
  bug report with no zone, offset clash, runs, change logs, calendar-edge rows, tableless zone
  entries, and the Claude review cases); tests/test_zone_spans.py (two zones, two
  tables joined, daylight time, same-instant disagreement, a zone inside another table's run,
  unusable dated and undated values, undated names, one clock under two names, fractional
  seconds, a travelling synthetic Android, the reader with and without an expert's zone, a claim on a phone
  that crossed zones on its day, the case screen offering no zone, a zone given before the
  phone showed a change named as set aside on the case screen and in the report, a claim
  that names no phone among several, and the timeline's phone flag); tests/test_first_read_fixes.py
  (the timeline note on the screen and in the report); test_zone_same_clock.py unchanged
  and passing; tests/test_leapp.py (#337's log tests, updated to the gated log) and
  test_validation_run.py (driver cases for logged changes and report-only zones) changed and
  passing. Not run on any real LEAPP output: the new tables'
  value forms come from parser code only (unverified on real phones).
- Open: Device Health Services' Timezone text form is not stated by its parser; if a real phone
  writes an offset or another form there, that phone now gets no zone (a value this reader
  cannot read), never a wrong one. The spans are recorded and listed but not yet read: checks,
  the timeline and claim windows still read only the phone's one zone, so a travelling phone's
  timed claims stay untested; moving them to `zone_reader` is the next PR (plan
  baker/plans/zones-and-copies.md). The spans assume the phone stayed in one zone between two
  records of that zone up to 31 days apart (a chosen bound, not measured; a trip there and back
  between them is not seen). An undated name no dated record names (such as an iPhone's Last
  Bootstrap Timezone) gives no spans at all. A powerlog offset may match the zone within an
  hour of the row, for rows logged at a daylight-time change. A malformed zone table is listed
  and the phone then gets no zone; its records still import. Unverified on real iOS logs:
  whether logd writes "Time zone changed" only on a real change; if it also writes it when the
  same zone is set again, or at a daylight-time change of the same zone, a one-zone iPhone loses
  its zone (claims stay untested, none misread). To check on a real iOS log before the next
  validation run.
  The validation driver (eval/validation/hickman_run.py) now refuses to give one zone to a phone
  that logged a change, as it does for two names.
- Affects: capabilities (more phones get their recorded zone; a phone with a clash, a logged
  zone change or an unreadable zone table gets none, which a phone that got one before may now);
  the examiner's workflow (no zone can be given for a phone the import found to have changed
  zone, and one given before is shown as set aside, not read); the report (0.45.3: one new
  Limitations item; a truer timeline note)
- Status doc: pending: section "Importers (main)", LEAPP entry: change `leapp` 0.4.3 to 0.4.4
  (add "0.4.4 #336" to its version list) and after "the Android zone is read from ALEAPP battery
  usage v4 and v9" add "; since 0.4.4 also from iLEAPP Biome Device.TimeZone, ALEAPP Device
  Health Services battery tables and a bug report's zone, and a powerlog name whose stated
  offset it lacks sets no zone; a phone with no one zone has its known zone spans recorded and
  listed on the coverage page, not yet read by checks (#336)"; and in the paragraph "The
  examiner can give a phone's time zone when its extraction records none", after "#253)" add
  " Not for a phone the LEAPP import found to have changed zone: none can be given, and its timed
  claims stay untested; a zone given before is listed as set aside (#336)." In "Report version",
  change "0.45.2 on main" to "0.45.3 on main" and add "0.45.3 a zone the expert gave a phone the
  import found to have changed zone is listed in Limitations as set aside, with who gave it and
  when (#336)" (renumber if another report version lands first).
