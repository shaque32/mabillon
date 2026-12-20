## 2026-12-19: LEAPP: one database read under two paths stores each record once (#341)
- Changed: LEAPP importer 0.4.1. When the paths an artifact's manifest entry lists name one
  file more than once (`times_read`, `file_names`: two plain paths equal with `data/user/0/` read
  as `data/data/`, or a Magisk mirror path whose part after `.magisk/mirror/` is the end of a
  plain path, whatever extraction folder either sits in; either slash; a row value is compared
  as a file only when it is one of the listed paths), and every distinct row of its table is held a
  multiple of that many times, the importer keeps one row per set of copies and sets the rest
  aside (`rows_skipped` `same_database_read_twice`, on the attention line; copy -> kept row in
  `leapp.rows_read_twice`). Otherwise every row is kept, and each message or call stored from
  that table (any row, since a copy may differ in a value not compared as a path) is flagged `may_be_read_twice` and listed in `numbered_copy_records`,
  so a message count over it is inconclusive (a message built from several rows is flagged when
  any of them is); a call count stays open through the count check's 60-second twin rule, which
  a copy and its row always meet. `leapp.rows_read_twice` lists the first 50 copies per table
  and counts them all (`copies_set_aside`; duet note on e772055). Why: on main such a package's SMS (and any table keyed by
  a message id) stops the import on a repeated id, its MMS parts are joined twice into one text,
  and its calls and other row-keyed records are stored twice. Calls were already held open by
  the count check's 60-second twin rule, and texted messages by its look-alike rule, but a
  message with no text stored twice could pass an "at least N" count. The plain side of the
  import check applies the same rule on its own (eval: `dump_lava` 1.1.0 `read_twice_copies`,
  used by `leapp_rules.package_records` and `score_leapp` bar 8 and Google Messages pairing).
  Evidence is from development data only: the public Android 13 development phone's ALEAPP run
  (v5 dev-leapp a13.zip) lists `data/user/0/<app>` beside `data/data/<app>` for four tables
  Mabillon does not read (`get_googlecallscreen` 62 rows, 31 distinct; `session_preferences`
  60/30; `session_account` 2/1; `fcm_kik_blanks` 20/10), each every row exactly twice. That
  phone is rooted with Magisk but lists no mirror path; a Magisk mirror is the same shape and is
  covered by synthetic tests only: the Magisk part is unverified on a real package.
- Where: PR #341 (branch claude/project-thread-jc9qvd)
- Verified: after the Claude review on #341: an MMS from parts not all held twice is flagged; a
  Windows (backslash) path, a path with a folder before `data/user/0/`, and a Magisk mirror beside
  its own path under an extraction folder (even one called `data`) name one file, in the importer
  and in `dump_lava` (all fail on the first push); free text holding a path is never read as a
  path; rows are grouped by a digest of their values, so a large table read twice holds only row
  ids in memory. Review 4: a Google Messages message whose later part is held twice is flagged;
  the scorer maps a gold key citing a copy row to the kept row's record, and works out each
  table's copies once. Review 5: the validation run's call-log gate (`hickman_run.call_log_check`)
  counts a copy set aside as read, so a call log LEAPP read twice no longer stops the run (it did
  on the first push; on main the doubled package passed with every call stored twice). Review 6: every
  record of such a table is flagged, not only rows that repeat (declined in review 1, taken when
  raised again: it fails closed). New tests in tests/test_leapp.py (Magisk mirror under two roots, data/user/0, paths
  naming different files, rows not all held twice) fail on main (the Magisk case stops on
  `UNIQUE constraint failed: messages.id`; the data/user/0 case stores 6 calls for 3) and pass
  here; tests/test_import_check.py: a package with every table read twice through a mirror
  passes I1 and I2 on the synthetic Android phone and app tables. LEAPP, import check, score,
  dump_lava and coverage suites pass. On the dev Android 13 run no table Mabillon reads lists one
  file twice, so its import is unchanged (unverified by a re-import here).
- Open: the Magisk mirror shape is unverified on a real package (synthetic tests only). The
  import check's plain side follows this PR's own reading of the shape, so a doubled package read
  by it is no independent evidence; the frozen-commit LEAPP re-check builds its own. An artifact
  whose listed paths name one file twice, but whose rows are not all held that multiple and are
  keyed by a message id, still stops the import on the repeated id, as on main (its plain
  sentence for the examiner is parked in PR L). A table whose listed paths name one file twice but whose copies differ
  in any value that is not one of its listed paths (none seen) keeps every row, each flagged. The other LEAPP fixes (PR L) are a separate PR. Version: 0.3.3 is #337's and 0.4.0 #289's
  (both merged first); #307 and #336 also bump the LEAPP importer and renumber after this.
- Affects: capabilities (LEAPP packages that list a database twice now import once per record)
- Status doc: pending: in "Formats" replace "iLEAPP and ALEAPP output `leapp` 0.3.3" with
  "iLEAPP and ALEAPP output `leapp` 0.4.1", and replace "names one zone only): phone messages"
  with "names one zone only; 0.4.0 #289: message services and call kinds; 0.4.1 #341: a database
  LEAPP read under two paths, such as a Magisk mirror, stores each record once): phone
  messages". After #289's own edit, its "iLEAPP and ALEAPP `leapp` 0.4.0" line reads 0.4.1.
