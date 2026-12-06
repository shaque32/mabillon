## 2026-12-06: Filler 16: a reply or an answer does not get another act's clock time (#PRNUM)
- Changed: the v5 fidelity audit (2026-12-05) found one wrong window, V150: in "at approximately
  3:38 p.m., SUBJECT-3 sent the SECOND PHONE a picture, after which SUBJECT-2 wrote "Got it."" the
  reply got the picture's time, the class v4 failed on. V068 was the same kind of mistake inside
  tolerance: 'answered SUBJECT-3's question "Are you here yet?" within a minute, at about 3:04
  p.m.' gave the question the answer's time. In `core/audit/assumption_filler.py` (assumption
  filler 15 to 16) a clock-time range is now refused, on the model's path and on code's own
  stated-range path, when the claim joins two acts in order (", after which", "after that",
  "followed by", "and then", "subsequently") and the range's own words hold no joining word, or
  when the quoted message is what an answer or a reply answered ('answered X's question "..."',
  "replied to X's message"). "answered" is now another act on a quoted message for code's own
  time row, as "replied" already was. Such a claim goes untested rather than tested in a
  borrowed window. A range of whole days still dates both acts ("On March 12, PETROV replied
  ..., and then wrote ..."), and a range whose words hold the joining word stays read
  ("and after that call", case01 C11).
- Where: branch claude/project-thread-pe8xn9
- Verified: `tests/test_fill_quotes.py`: `test_a_reply_after_another_act_does_not_get_that_act_s_time`
  (5 wordings) and `test_an_answer_within_a_minute_does_not_date_the_question` fail on filler 15
  and pass; `test_one_act_with_its_own_time_keeps_it` (2). `tests/test_fill*.py`,
  `tests/*filler*.py`, `tests/test_call_parties.py`, `tests/test_fewer_calls.py`: 1,464 passed.
  Free replay of the two spent v5 passes' stored answers (no model call, $0; the v5 phones and
  claims are development data now that v5 is scored), filler 15 against 16 on the same answers:
  only V150 and V068 change, both from tested to untested (no assumption kept); every verdict
  is unchanged (140 unproven, 9 contradicted, 1 supported); false Supported 0 of 113, false
  Contradicted 0 of 88 in R1 and R2, bar 4 (v5 wording) 1 of 62 on both; code-checked 46 to
  44. `make eval`: CI on the PR, numbers in the PR description. Cloud container, Linux x86_64,
  2026-12-06.
- Open: the refusal is broad: a joining word after the timed act's own quote (', then went
  offline') also holds the claim, a small coverage cost in the safe direction. "after" alone
  joining two clauses ("after SUBJECT-3 sent a picture, SUBJECT-2 wrote ...") is not read as
  a joining word, since an open range "after 3:38 p.m." is a range of its own; a bare offset
  with no answer ("read it within a minute") still leaves the clock time to the first act, as
  filler 10 did. Checked on the spent v5 set and development phones only.
- Affects: capabilities (which message claims code tests)
- Status doc: pending: section 2 table, step 5 (Assumptions): add "Filler 16 gives no clock time
  to a reply or an answer when a claim joins two acts in order (', after which X wrote',
  'followed by', 'and then') or quotes the message an answer answered, so such a claim goes
  untested rather than tested in a borrowed window (v5 fidelity audit, V150)." Header "Other
  versions": assumption filler 16.
