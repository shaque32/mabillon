## 2026-12-30: an answer to the phone-zone question stands only for the file it was given for (phone-zone hold 1.0.1) (#405)
- Changed: a phone's device id comes from its file's name. So a file removed before the first
  audit, and another file added under the same name, gives a different phone the same id. The
  answer to the phone-zone question was kept by device id and zone alone, so a "Yes, it kept this
  zone" given for the old phone stood for the new one. Its results were not held, and the
  question read as answered (Grok's post-merge check of #403 on a80574c8). Each answer now names
  the SHA-256 of the phone's file in its audit-log entry (`zone_hold.FILE_KEY`, `source_sha256`).
  `zone_hold.answers` reads an answer only while the phone's file has that hash, so a phone from
  another file is asked again: on Set up, on the Case page, by the hold and in Limitations. The
  same file removed and added again keeps its answer, since its bytes are the same. An answer
  logged before 1.0.1 names no file. It is read only if it was given after the phone's file was
  imported, so it was given for that file, and the report of an audit that used it still lists
  it. Given earlier, it counts as not given. The same carry-over existed for a
  zone the examiner gave a phone whose file states none (core/zones.py reads it by device id).
  Removing a file now first clears, in the audit log, every zone given to its phone, whether it
  is read or set aside (a `device.timezone` entry with no zone and `removed_with`, by the expert
  who removes it; `core/casework/remove.py`). So the zone never outlives its file and never keeps
  it. The document's names for a phone already keep its file until they are cleared, and a
  phone's owner rows go with the file. The tracer's report reader skips a cleared zone. Citation tracer 0.9.1, after #397's 0.9.0. The citation tracer (`eval/fidelity/phone_zones.py`) and the independent reference
  (`eval/zone_hold_signed.py`) read answers by the same rule. An empty `source_sha256` names no
  file in all three. The answer form (`ui/zone_question.py`) and the given-zone forms
  (`ui/setup_phones.py`) send the SHA-256 of the file the page showed. The answer and the zone
  are read and written in one write (`db.together`) and refused once another file holds the
  phone's id ("this phone's file was replaced since the page was shown; open the page again")
  (Grok's review of #405 on c44ba708).
- Where: PR #405 (branch claude/project-thread-igghd5)
- Verified: Intel Xeon @ 2.10GHz, 4 cores, Linux, Python 3.12, 2026-12-30, model-free, on aa16aa70
  (main a80574c8 with this change). tests/test_zone_answer_file.py (case01 and case03 phones,
  imported and removed as the screen does). A phone from another file under the same name is
  asked again and held, and Limitations list no answer for it. The same file added again keeps
  its answer. Replacing one of two phones leaves the other's answer. An answer naming no file
  counts as not given unless it came after its file's import (review fix on 80132738). After an
  audit, an answer for another file is not used and the phone is
  listed as not answered. Removing a file clears a zone given to its phone
  first, including one the screen can't clear, in the same write as its rows (a removal that
  stops keeps both), and names keep the file until they are cleared.
  The tracer and the reference read every answer case alike (review fixes on dac3911a). Without the fix, 4 of the answer tests fail. Signed cases (181 claims): hold off and
  "kept" give main's verdicts exactly; unanswered, the same as 3ca41b58 (23 decided, 0 wrong). The
  587 practice claims are identical to 3ca41b58's. The independent reference on 500 new logs (seed
  40001): 0 differences, 0 decided though a zone of a phone in question changes them, 0 held for a
  phone the check does not read. V030, V096 and V152 are Unproven unanswered and Contradicted on
  "Yes", as before. 732 zone, fidelity, removal and report tests pass.
- Open: an audit stored before the hold, or run with it off, keeps its decided verdicts, and the
  report doesn't say the hold did not judge them (Grok's second finding). It is on the after-v6
  list by the overseer's ruling 2026-12-30; no customer case is that old.
- Affects: capabilities (a replaced phone is asked the zone question again; removing a file
  clears a zone given to its phone)
- Status doc: pending: section 8, the phone-zone question line: add "an answer stands only for the
  file it was given for (its SHA-256); removing a file clears a zone given to its phone".
