## 2026-12-30: Impossible dates, a corrected file, and a removed file's rows (#407)
- Changed: three faults of the 2026-12-30 bug hunt, and a fourth found on the way.
  - **A date no phone can have is no usable time.** A record dated before 1990, or more than two
    days after the day its file was imported, stopped several pages and the report, or stretched a
    span or a pace over decades. One rule (`core/usable_time.py`) now reads a message
    or a call dated so as a record with no usable time: kept, listed with the time as the file writes it ("time unknown (source shows
    ...)"), and out of every pace, span, chart and coverage. The checks read it as they already
    read a record with no time: it may belong to any range, so a count or an absence it could
    change is inconclusive. It is listed after its conversation's records that have a time, and
    no message is called near a call with such a date. The screens and the report say "no usable
    time" for it. A phone whose clock really ran more than two days ahead of the import is read
    the same way: its records are listed as the file prints them, and time checks they could
    change stay open. Set up, beside each file, and the report's Limitations say how many messages
    and calls of the file have such a date, and where the first ones are.
  - **A corrected file of the same size is read again.** The kept search index behind quotes and
    exhibits was told apart by how many messages the case held and how long they were, so a file
    removed and imported again with as many messages of the same lengths could show one message's
    words under another's sender and time. It is now told apart by each file's SHA-256, id and
    import time as well.
  - **A removed file's rows are wiped.** The audit log says when ("Wiped the removed file's rows
    from the case."). While that could not be finished, the case page and Set up say so. The form
    that removes a file says that a backup made before the removal still holds it.
  - **A removal and its log entry are one write.** The rows went first and the entry after, so a
    disk that filled up between the two left a file gone and the log silent. The same holds now
    for a report Mabillon takes back at import (wrong date order, no report tables).
  - **A refused report that could not be taken back is named, and no audit starts.** On a nearly
    full disk such a report stayed in the case, its dates read in the order just refused, while
    the page said "Not added". Now the import, the case page and Set up say that it is still
    there and why, the audit does not start from the screen (the command line's own does), and
    Mabillon takes it out when the case opens again with room. A report imported from the command line is left as it is.
  Versions: assumption filler 42; absence 1.4.4, caller 1.2.5, count 1.6.7, nearest 1.1.4, time
  1.6.8, weekday 1.2.6; alternatives 1.2.5; report 0.58.0; citation tracer 0.14.0 (it has its own
  copy of the date rule and reads the changed words).
- Where: PR #407
- Verified: 2026-12-30, cloud container (Linux, 4 cores), $0, synthetic and public phones only.
  tests/test_removed_file.py and tests/test_usable_time.py fail without the fixes. The 663 stored
  practice claims and the 181 signed ones, each run on this branch and on its base: every verdict,
  reason, check and stored row the same but for the version numbers. Three practice phones
  audited again from stored answers: the same. (These three ran before the lines in Set up, on
  the case page and in the Limitations were added; no check or verdict code changed after.) The
  citation tracer on the phone that holds a message dated 1972 (v5, 312 pages): 0 mismatches.
  The line on a file not cleared was also tried by hand on a disk that was really full, plain and
  encrypted: it shows, stays while the disk is full, and is gone once the case opened with room.
  Every test file but the held-out case's was run; the tests that name a changed sentence or
  version were updated. Joined with #401's last commit, the test files either change touches were
  run again: all pass. A refused import was also tried on a disk that was really full. Eval numbers: from CI, in the PR.
  Wiping took 0.4 s on a made-up phone of 201,954 messages, 1.2 s on the same case encrypted
- Open: the date rule covers the times of messages and calls, not those of a phone's zone records. In
  a LEAPP phone with one recorded zone, a zone record dated 1970 or 2099 stretches the span in which
  a time check does not wait for the examiner's answer about the zone, so a check outside the real
  span can pass or fail where it should wait (`core/audit/zone_hold.py`, `_leapp_covered`). Main has
  this too; #412 closes it. An import's rows and the reader's own log entries are one write, but the entry that names
  the examiner comes after: if only that one fails, the screen says "Not added" though the file is
  in the case. A backup whose log entry fails stays in its folder. Both as before. The
  Gaps page counts records with an impossible date together with those that have no time at all. No
  practice phone shows a removed file or, but for one record, an impossible date: tests cover both.
- Affects: capabilities, privacy (a removed file's rows), customer-facing claims (none new)
- Status doc: pending: in the version list, set the versions above. Section 8, after "a wrong file
  can be removed before the first audit, logged with its SHA-256 and reason": add "and its rows
  are wiped (logged as case.wipe_removed; the case page and Set up say so while that could not be
  finished)". In the Timeline and Gaps row, add "A date before 1990
  or more than two days after the file's import is no usable time (core/usable_time.py): the
  record is listed with the time as written and is in no pace, span or coverage;
  Set up and the report's Limitations say how many a file has."
