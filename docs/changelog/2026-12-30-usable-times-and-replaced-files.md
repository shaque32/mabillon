## 2026-12-30: Impossible dates, a corrected file, and a removed file's rows (#407)
- Changed: three faults of the 2026-12-30 bug hunt.
  - **A date no phone can have is no usable time.** A record dated before 1990, or more than two
    days after the day its file was imported, stopped several pages and the report, or stretched a
    span or a pace over decades. One rule (`core/usable_time.py`) now reads it as a record with no
    usable time: kept, listed with the time as the file writes it ("time unknown (source shows
    ...)"), and out of every pace, span, chart and coverage. The checks read it as they already
    read a record with no time: it may belong to any range, so a count or an absence it could
    change is inconclusive. It is listed after its conversation's records that have a time, and
    no message is called near a call with such a date. The screens and the report say "no usable
    time" for it. A phone whose clock really ran more than two days ahead of the import is read
    the same way: its records are listed as the file prints them, and time checks they could
    change stay open.
  - **A corrected file of the same size is read again.** The kept search index behind quotes and
    exhibits was told apart by how many messages the case held and how long they were, so a file
    removed and imported again with as many messages of the same lengths could show one message's
    words under another's sender and time. It is now told apart by each file's SHA-256, id and
    import time as well.
  - **A removed file's rows are wiped.** The audit log says when ("Wiped the removed file's rows
    from the case.").
  Versions: assumption filler 42; absence 1.4.4, caller 1.2.5, count 1.6.7, nearest 1.1.4, time
  1.6.8, weekday 1.2.6; alternatives 1.2.5; report 0.58.0; citation tracer 0.14.0 (it has its own
  copy of the date rule and reads the changed words).
- Where: PR #407
- Verified: 2026-12-30, cloud container (Linux, 4 cores), $0, synthetic and public phones only.
  tests/test_removed_file.py and tests/test_usable_time.py fail without the fixes. The 663 stored
  practice claims and the 181 signed ones, each run on this branch and on its base: every verdict,
  reason, check and stored row the same but for the version numbers. Three practice phones
  audited again from stored answers: the same. The citation tracer on the phone that holds a
  message dated 1972 (v5, 312 pages): 0 mismatches. Every test file but the held-out case's was run;
  the tests that name a changed sentence or version were updated. Eval numbers: from CI, in the PR.
  Wiping took 0.4 s on a made-up phone of 201,954 messages, 1.2 s on the same case encrypted
- Open: the Gaps page's own count of such records is a separate change. No practice
  phone shows a removed file or, but for one record, an impossible date: tests cover both.
- Affects: capabilities, privacy (a removed file's rows), customer-facing claims (none new)
- Status doc: pending: in the version list, set the versions above. Section 8, after "a wrong file
  can be removed before the first audit, logged with its SHA-256 and reason": add "and its rows
  are wiped (logged as case.wipe_removed)". In the Timeline and Gaps row, add "A date before 1990
  or more than two days after the file's import is no usable time (core/usable_time.py): the
  record is listed with the time as written and is in no pace, span or coverage."
