## 2026-12-22: LEAPP import: raw times and texts exactly as written, a repeated message id refused in plain words (leapp 0.4.3)
- Changed: Three known traps in the iLEAPP and ALEAPP import. (1) A time's raw value was LEAPP's
  epoch followed by "(LEAPP UTC epoch)", words no file holds; it is now the cell with nothing
  added. The report (0.47.0) and the app name such a number beside the value instead ("printed
  1706799845 (UTC epoch seconds)"), and the citation tracer (0.3.1, eval only) reads that. (2) An MMS's or Google Messages message's text parts lost the spaces at their ends; they
  are now stored as written, as an SMS already was, and a part of only spaces is still no text.
  (3) One message id naming two messages: two `get_sms_mms` rows stopped the whole import with
  "UNIQUE constraint failed: messages.id", and MMS or iOS rows that state different details were
  joined, one person's words under the other's name. A phone's store never repeats an id, so
  the output may hold two message stores (two users of the phone, or a store and a copy of it)
  and its calls may be two people's: it is now refused before anything is stored, in plain words
  that name the table and the id and say what to do.
- Where: PR #369
- Verified: Full tests pass (17,242 after taking main 67dca15d; the free replay of the 663 stored
  claims moves nothing) and make eval is unchanged (case01 gated 1.00, hostile PASS, case02
  aggregate 0.90, 0 false supported). Two synthetic outputs (one iLEAPP, one ALEAPP) and the LEAPP
  outputs of the two public development phones (Android 13, iOS 15) hold the same records before and
  after in every table but for the raw time's added words and the importer version; neither phone
  repeats a message id. New tests: each trap, Google Messages' copy of an MMS with spaces still
  found, and the import check's own rules reading the same rows alike.
- Open: `local_str` (core/audit/checks/_common.py) prints the bare number with no note
  ("(printed 1706799845)"), so it shows in the time, weekday, caller and absence checks' details
  and in the alternative explanations (core/hypotheses/explain.py). No verdict reads it. The
  one-line fix and its LEAPP test go in their own PR right after this one, since the checks are
  not changed here. No real or public export with a repeated MSG ID has been seen; the case is
  synthetic. The scored import check runs so far read the old importer: a fresh one is owed before
  pilot use. A voicemail or blocked call's other party is still not stored as a side of the call
  (a choice for the count and absence checks, not changed here).
- Affects: capabilities (an output whose MMS or iOS rows were joined is now refused). A case or
  bundle made before keeps its old raw times and texts until the file is imported again; a call's
  record text shows its raw time, so that text loses the added words. Verdict rules, privacy and
  customer-facing claims none.
- Status doc: pending: importer line `leapp` 0.4.2 -> 0.4.3 (raw times and message texts exactly
  as LEAPP wrote them; an output where one message id names two messages is refused in plain words);
  report 0.45.2 -> 0.47.0; import check 1.3.1 -> 1.3.2; citation tracer
  0.3.0 -> 0.3.1.
