## 2026-12-29: a result another time zone would change waits for the examiner's answer about the phone (phone-zone hold 1.0.0, report 0.55.0) (#403)
- Changed: a UFDR, Excel, AXIOM or LEAPP file can state one time zone for a phone without saying
  whether the phone was in another zone earlier, and a claim that writes no zone was read in that
  zone alone. Now each check that passes or fails on such a reading is judged again with the
  claim's same clock time read in one zone per UTC offset in use that day, and a window longer
  than an hour also with its start and end in two zones (the pair rule). When any gives another
  result, the result waits: stored inconclusive, its detail saying why after
  `zone_hold.HELD_MARK`. The near miss is offered only when every zone tried gives the same record.
  Never held: a claim that writes its own zone, a zone the examiner gave, a LEAPP phone whose own
  dated zone records cover the window, or a phone the examiner said kept its zone. A file that
  says UTC is asked like any named zone. The hold sits after the checks and changes only their
  outcome; `core/audit/rules.py` is not touched (`core/audit/zone_hold.py`, wired in
  `core/pipeline.py` through `Components.zone_hold`, on by default; `core/zones.read_as`).
  The examiner answers one question per phone, "Was this phone in <zone> on every date its claims
  name?", with "Yes, it kept this zone", "No, it was in another zone" or "I don't know" (Case page
  and Set up's Files step; `actions.answer_zone_question`, audit-log action `device.zone_answer`,
  expert only; a changed answer marks the claims it touches Not current). Only "Yes" lets results
  stand. While a phone is unanswered, the claim page and the report print the signed waits line
  (with a link to the question) beside a window with a held result, and the stored detail says it
  waits for the answer; once each phone it is read in is answered "No" or "I don't know", a line
  and the detail say the answer given means the result is not used (`zone_hold.NOT_USED_LINE`,
  `NOT_USED_MARK`); after "Yes", neither. Report 0.55.0 lists each answer, and each unanswered
  phone with a held result or a near miss the hold dropped (`zone_near_held` in the claim's
  `pipeline.claim` audit-log entry), in Limitations, saying what is not used, never what a
  claim's verdict will be; an answer newer than the audit says "The audit in this report ran
  before this answer and did not use it." "Not current" now names a zone answer among the changes
  that need the full audit. The question, choices and waits line are as Arsh signed them
  2026-12-25 07:33Z (draft sha256 374c62db); the other lines are new, read by the fidelity thread
  and ruled on by the overseer 2026-12-29 (none needs a signature).
  Which phones (the overseer's ruling 2026-12-29 on the Claude review): a result is held only
  on the phones the assumption names, or, when it names none of them with this file-stated zone,
  on every phone whose file states it, unless the examiner gave that zone for a phone it names
  (`ZoneHold.phones`). A rerun moves only those phones (`zones.read_as(zone, phones)`); a phone
  whose zone the examiner gave, one whose file states another zone and one with none stay as
  they are. The near miss moves only held windows and tries every held window's zones and pairs
  (`zone_hold.near_tries`). An answer changed after the audit is listed beside the one the audit
  read. Review fixes on #403: a phone answered "Yes" and a LEAPP phone whose own zone records
  cover the window are each left out one at a time, so a mix of the two never holds the covered
  one (Claude duet on e0e6013f); every rerun moves the phones of the assumption it reruns, not of
  its reread window; the run's components record the hold (`core.audit.zone_hold@1.0.0`), and a
  re-run of the verdicts over checks the hold did not judge says they are older; Limitations read
  the zone answers of the audit the report shows (`pipeline.view_run`).
  Speed: the hold judges every zone and pair without running each one where a traced earlier run
  stands for it (`core/audit/checks/_trace.py`), and the checks read the case once per claim
  (`_common.reads_kept`). The eval and the scripted demo answer "Yes, it kept this zone" at setup
  (`eval/run_pipeline.run_once`, `eval/demo.build_scripted`); `make eval` prints one more line,
  what is decided with the question unanswered (`eval/zone_unanswered.py`).
- Where: PR #403 (branch claude/project-thread-igghd5)
- Verified: Intel Xeon @ 2.10GHz, 4 cores, Linux, Python 3.12, 2026-12-29 and 30, model-free.
  On 3ca41b58 (main 6d869316 with this PR): signed cases (case01 and case03 to case06, 181
  claims), hold off and answered "kept" both give main's verdicts exactly (39 decided, 0 wrong);
  unanswered, 23 decided, 0 wrong, the same 16 waits as the signed draft. The fast hold against
  the hold that runs every zone and pair directly, on the same tree: 0 of 587 claims differ
  (signed 181; a13 150, ios15 106, v5 150 replaying stored filler answers). An independent slow
  hold written from the signed words, which moves phones by rewriting a copy of the case's
  devices table and models a phone's own zone records (`eval/zone_hold_signed.py`, logs with 2
  and 3 phones, given zones, covered phones, claims naming no, one or two phones, every answer):
  500 logs, 0 differences, 0 results decided though a zone of a phone in question changes them, 0
  held on a phone the check does not read; with the rule before 3ca41b58 it finds 20 differences
  and 12 such holds on 300 logs of the covered variants. Earlier, on the join with #398 (74b95d4f):
  2,000 of its logs, 0, 0, 0. Invented logs (`eval/zone_hold_random.py`): 1,500 on 38acfd3e, 0
  differ. Full suite (every file but case02's) on 07116fbc: 22,735 passed (one #396 test needs the
  cloud client package, which that container lacks). Tests: tests/test_zone_hold.py, _fast.py,
  _random.py, _cases.py, _signed.py, _no_side.py, test_zone_question_ui.py,
  test_zone_answers_report.py, test_zone_answer_words.py. Speed (2026-12-25, same machine): the
  hold's own work on a 200,000-message phone is about 0.05 s a claim on the demo, 1.1 s on a
  month-long absence and 2.2 s on a month-long count. `make eval` (07116fbc): see the PR
  description. Tracer 0.8.4 (fidelity thread): 0 mismatches on 959 pages at e0e6013f, and on v5's
  311 pages at 471a9643.
- Open: until Mabillon can read a zone per date range, "No" and "I don't know" keep those claims
  unproven. The trace notes what Python sees; a future check that hands a window end to C code
  without a Python call would need its run marked used. In case05, C30 (a count over the night
  the clocks went back) also waits unanswered, because rule 2d (rules 0.11.0) no longer lets
  accepted messages carry a count whose check did not pass. How many true claims on a real phone
  end up waiting is unverified.
- Affects: capabilities (a check result can wait for an expert's answer about a phone's zone;
  more claims may stay unproven until answered), performance (small, measured above),
  customer-facing claims (a time read in a file's stated zone is no longer taken as settled when
  another zone would change the result)
- Status doc: pending: section 2, row 6 (Checks): add "A pass or fail read in a zone only the file
  states is judged again in one zone per UTC offset that day (and, for a window over an hour, with
  its two ends in two zones); when another zone gives another result it is stored inconclusive and
  waits for the examiner's answer about the phone (core/audit/zone_hold.py 1.0.0, signed
  2026-12-25)". Section 8, after the examiner's phone time zone: add "The examiner answers, once
  per phone whose zone only its file states (UTC included), whether it was in that zone on every
  date its claims name (Yes / No / I don't know; audit-log action device.zone_answer); only Yes
  lets results that wait stand; each answer is listed in Limitations". Report version line: add
  "0.55.0 the phone-zone answers in Limitations and the waits line beside a window". Section 7:
  add "With the phone-zone hold on, its own work on a 200,000-message phone is about 0.05 s a
  claim on the demo's claims, 1.1 s on a month-long absence and 2.2 s on a month-long count
  (model-free, 2026-12-25, Xeon 2.1 GHz)". Section 10: add "Every eval run answers the phone-zone
  question 'Yes, it kept this zone' at setup; make eval also prints what is decided with it
  unanswered".
