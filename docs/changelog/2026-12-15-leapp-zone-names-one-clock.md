## 2026-12-15: LEAPP import: several zone names that are one clock set one zone (#297)
- Changed: A LEAPP output whose tables recorded two or more zone names got no zone, so the v6
  driver stopped ("--phone-zone: ... recorded 2 zones ..., so no one zone can be given for it")
  and every stated window on that phone was refused. Disclosure: this fix was made after a
  held-out v6 build failed, under the signed v6 plan, section 6, from that build's error text
  only; no held-out data was opened, and the tests use other zone pairs. Now the names count as
  one zone when they are one clock over the phone's records: every name has the same UTC offset
  at every instant from the phone's earliest dated record to its latest (messages, calls,
  locations and the zone rows), widened by a day at each end. The check compares offsets
  (`core.zones.same_clock`: both ends, every hour, and the exact second of each offset change
  between hours), not whether this tzdata build lists one name as a link to another. The name
  stored is the one the phone recorded last (a tie, or no dated zone row, goes to the first name
  in alphabetical order); every name stays in `leapp.device.zones_seen`, `leapp.device.same_clock`
  keeps the names, span and choice, and the coverage page shows an info item naming them all
  (`leapp_timezone_same_clock`). Names that differ at any instant in the span, a zone value the
  reader cannot read, or a phone with no dated record still set no zone, as before. The v6
  driver (`eval/validation/hickman_run.py`) runs such a phone in that zone and accepts any of its
  names as `--phone-zone`. Also (overseer, on 2153f50): a LEAPP epoch is now read as
  1970-01-01 UTC plus its seconds instead of the platform's `fromtimestamp`, which on Windows
  refused times before 1970 or after year 3000 that Linux and macOS read, so one file stored
  different rows on different systems (a bundle's rows digest would not verify across them).
  Every system now stores any time in years 1-9999; values in ordinary ranges are unchanged
  (400,000 random epochs compared equal on Linux). LEAPP importer 0.3.0 to 0.3.1. UFDR and Cellebrite Excel give one
  zone field, so they need no change.
- Where: PR #297 (branch claude/project-thread-jc9qvd)
- Verified: tests/test_zone_same_clock.py (15): Asia/Calcutta with Asia/Kolkata passes;
  America/New_York with America/Toronto passes over 2020-2024 and is refused over 1973-1975
  (US winter daylight time in 1974, not in Ontario); America/New_York with America/Chicago is
  refused; America/Indiana/Indianapolis with America/New_York passes from 2007 and is refused
  from 2005 (Indiana kept no daylight time until 2006), also when only a message, not a zone row,
  is from 2005; a change found between two samples is checked at its exact second; tie and
  unread-value cases. Driver test in tests/test_validation_run.py. 447 LEAPP, zone, coverage and
  driver tests pass (cloud container, 2026-12-15, tzdata 2026f). Epoch reading: tests run in CI
  on Ubuntu and Windows assert the same stored time for 9999, year 3000, pre-1970 and fractional
  epochs, and no time past 9999, NaN or infinite.
- Span: the names are proven one clock only over the span, which is built from every dated
  record table in `core/schema.sql` (messages, calls, locations: the only tables with a record
  time; the other `_utc` columns are review and audit times) plus the zone rows. A check can
  pass or fail only on a stored record, and every stored record's time is inside the span, so a
  claim time outside it has no record to match (Grok review on c13f4b8; a test fails if a table
  with a record time is added to the schema and not to the span).
- Open: A change a zone makes and undoes within one hour is not looked for (none known). The
  held-out phone's own build has not been re-run here (that thread runs it). If #289 or #307
  lands first with LEAPP 0.4.0 or 0.4.1, the later lander renumbers.
- Affects: capabilities (a phone whose tables name one clock under two names now gets a zone, so
  its stated time windows are tested instead of refused)
- Status doc: pending: in the "Importers (main)" bullet at the top, add "LEAPP `leapp` 0.3.1
  (`core/ingest/leapp.py`; 0.3.1 #297: zone names that are one clock over the phone's records,
  the same UTC offset at every instant from its first to its last dated record, set one zone,
  the name recorded last, with every name on the coverage page)", or update that LEAPP entry's
  version and add the #297 note if the status refresh has already listed LEAPP there.
