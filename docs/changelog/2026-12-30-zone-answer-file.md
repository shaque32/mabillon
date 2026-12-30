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
  zone the examiner gave a phone whose file states none (core/zones.py reads it by device id). A
  file is now not removed while such a zone stands, as for the document's names for its phone
  (`core/casework/remove.py`, "a time zone given for its phone (clear it under Who used each
  phone)"). That counts only a zone the screen can clear: one that is read for a phone whose file
  states no zone. The citation tracer (`eval/fidelity/phone_zones.py`) and the independent reference
  (`eval/zone_hold_signed.py`) read answers by the same rule.
- Where: PR #405 (branch claude/project-thread-igghd5)
- Verified: Intel Xeon @ 2.10GHz, 4 cores, Linux, Python 3.12, 2026-12-30, model-free, on aa16aa70
  (main a80574c8 with this change). tests/test_zone_answer_file.py (case01 and case03 phones,
  imported and removed as the screen does). A phone from another file under the same name is
  asked again and held, and Limitations list no answer for it. The same file added again keeps
  its answer. Replacing one of two phones leaves the other's answer. An answer naming no file
  counts as not given unless it came after its file's import (review fix on 80132738). After an
  audit, an answer for another file is not used and the phone is
  listed as not answered. A file with a given zone or names is removed only once they are
  cleared, and a zone the screen can't clear never keeps a file. Without the fix, 4 of the answer tests fail. Signed cases (181 claims): hold off and
  "kept" give main's verdicts exactly; unanswered, the same as 3ca41b58 (23 decided, 0 wrong). The
  587 practice claims are identical to 3ca41b58's. The independent reference on 500 new logs (seed
  40001): 0 differences, 0 decided though a zone of a phone in question changes them, 0 held for a
  phone the check does not read. V030, V096 and V152 are Unproven unanswered and Contradicted on
  "Yes", as before. 732 zone, fidelity, removal and report tests pass.
- Open: a zone given to a phone whose import later found a change of zone (set aside) is not
  counted, since the screen can't clear it; another file under its name with no zone and no change
  would read it. An audit stored before the hold, or run with it off, keeps its decided verdicts, and the
  report doesn't say the hold did not judge them (Grok's second finding). It is on the after-v6
  list by the overseer's ruling 2026-12-30; no customer case is that old.
- Affects: capabilities (a replaced phone is asked the zone question again; a file with a given
  zone is removed only once the zone is cleared)
- Status doc: pending: section 8, the phone-zone question line: add "an answer stands only for the
  file it was given for (its SHA-256); a file whose phone has a given zone is removed only once the
  zone is cleared".
