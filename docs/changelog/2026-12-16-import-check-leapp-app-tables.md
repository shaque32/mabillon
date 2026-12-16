## 2026-12-16: Import check, LEAPP field sample on the app chat and call tables (eval only)
- Changed: `eval/validation/import_check.py` 1.3.0 extends LEAPP I1 and I2 from the phone's own
  tables to every app table the LEAPP importer reads. `eval/validation/leapp_rules.py` restates
  docs/ingest/leapp.md "Other chat apps" and "App calls" (still no core imports): the 17 chat
  artifacts, read through LEAPP's conversation view (`data_views.conversation`, which
  `dump_lava.artifacts` now passes on) or, for ALEAPP Telegram, the columns the docs name; the
  sender id only where the docs say it is read, never a receiver, a group id or a placeholder;
  a Telegram row whose whole text is a call notice as a Telegram call (sides only for a live,
  answered, sent or received notice with a sender; length only for an answered one); and the 5
  app call tables (direction, Missed, group calls, expected and empty columns, owner, length or
  end less start). The app records get their own seeded order (`sample.json` `app_order`) and
  walk (`i2.app_tables`, `i2.app_tables_pass`), so a scored run samples the phone's own tables
  again and the app tables apart; the sweep covers both; the hand read adds one record per app
  and kind from the app order. I1 by locator now also checks each record's kind (a call notice
  stored as a message is `records_stored_as_another_kind`). The verdict reads "LEAPP I2: phone
  and app tables" with the app records compared; `i2.pass` and the run's `pass` are a plain
  pass or fail when no stored table is left uncovered, and None ("pass on the covered tables
  only", tables listed) when one is and the covered tables pass; a failure is False whatever
  is left uncovered (second Claude review on #324). The sweep is also run per group (`i2.sweep_by_group`), so
  a hit in an app table fails only the app tables (Claude review on #324). A hand read that does
  not reach every app and kind the covered tables hold fails I2 (`i2.hand_read`: it is the only
  guard against the rules sharing the importer's reading). The LEAPP tables the importer does
  not import are listed beside the verdict from its coverage (`i2.not_imported_by_importer`), a
  coverage fact and never part of I2 (both asked by the overseer).
- Where: branch claude/project-thread-jc9qvd (PR to be opened)
- Verified: tests/test_import_check.py on synthetic LAVA only: clean ALEAPP and iLEAPP packages
  with Telegram (live and recovered rows, notices answered, missed, recovered, with no sender
  and not in the whole form, a trailing space), Instagram through LEAPP's view, WhatsApp, Viber
  and Line calls (no id, group, end before start, a To ID), iLEAPP WhatsApp messages (group id,
  no own id, unstated direction), Snapchat recovered rows, WhatsApp Missed Yes/No/other and
  Line Result other than NORMAL all pass with every field checked; the expected values for
  those shapes are also written out from the docs in a test; 10 planted app-table faults (text,
  direction, a group id as sender, a missed notice's length as 0, a recovered notice given a
  side, a missed call as answered, end less start off by 1 s, an unchecked Line shape given a
  direction, app, time) are each caught, as are a notice stored as a message (I1 kind), an app
  call with one party on both sides (sweep, app tables only), a table the rules leave out (pass
  None), a hand read that misses an app (fail) and an unread table (listed). 95 tests pass. Not run on any public, held-out or sealed package: the scored run is a fresh
  session's, on the merged commit.
- Open: deliberate differences from the importer's code, none met on synthetic data: a view
  with no sent value makes no row outgoing, and a notice must be the whole text (no trailing
  newline). Attachment names, chats, service and call kind are still not compared (as for
  UFDRs). Common-mode limit as before, hence the hand read. Checker memory on ios17.zip is
  unmeasured.
- Affects: none on capabilities, privacy, performance or customer-facing claims (eval code;
  writes only to the out folder given).
- Status doc: no change
