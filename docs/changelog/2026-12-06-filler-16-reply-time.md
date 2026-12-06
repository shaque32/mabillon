## 2026-12-06: Filler 16: a reply or an answer does not get another act's clock time (#283)
- Changed: the v5 fidelity audit (2026-12-05) found one wrong window, V150: in "at approximately
  3:38 p.m., SUBJECT-3 sent the SECOND PHONE a picture, after which SUBJECT-2 wrote "Got it."" the
  reply got the picture's time, the class v4 failed on. V068 was the same kind of mistake inside
  tolerance: 'answered SUBJECT-3's question "Are you here yet?" within a minute, at about 3:04
  p.m.' gave the question the answer's time. In `core/audit/assumption_filler.py` (assumption
  filler 15 to 16) a clock-time range, for any template and claim type, on the model's path and
  on code's own stated-range path, is now refused when:
  - the claim joins two acts in order (", after which", "after that", "followed by", "then",
    "subsequently", "whereupon", "to which", "in response"), unless the range is an open range
    read from the first act's time for the quoted message after the joining word: its own
    words hold the joining word and it runs from code's reading of the stated time (never the
    model's start) to the end of that day ("and after that call", 10:05 p.m. to midnight,
    case01 C11). The check is asked of the final range, so a model's end short of the day's
    end never keeps the first act's minute. A row whose quote and every clock time come
    before the joining word times the first act itself and keeps code's narrow reading
    ('At 9:10 p.m. PETROV wrote "...", then went offline');
  - the claim quotes a message and has another act ("sent", "received", "called", "asked",
    "wrote", "said", ...) with a reply verb ("replied", "responded", "answered", "reacted",
    "wrote/texted back") or a "when", "once" or "as soon as" clause, and no joining word ('a
    picture was sent ..., and PETROV replied "..."', 'When a picture was sent ..., PETROV
    wrote "..."');
  - the quoted message is what an answer or a reply answered: right after a message's noun or
    a possessive, curly marks included ('answered X's question "..."', "a reply to X's message
    '...'", 'in response to X's "..."', 'answered the question X sent, "..."'), or after
    "asked" in a claim with a reply verb ('When X asked "...", Y answered'). A quote after
    anything else is the reply's own words ('replied to the
    TARGET PHONE by iMessage: "..."') and keeps its time.
  "answered" is also another act on a quoted message for code's own time row, as "replied"
  already was. Such a claim goes untested rather than tested in a borrowed window. A range of
  whole days still dates both acts ("On March 12, PETROV replied ..., and then wrote ...").
- Where: PR #283
- Verified: `tests/test_fill_quotes.py`: `test_a_reply_after_another_act_does_not_get_that_act_s_time`
  (16 wordings), `test_the_model_s_choice_of_range_words_never_keeps_the_first_act_s_time`,
  `test_an_open_range_never_widens_the_first_act_s_own_row`,
  `test_an_open_range_starts_at_code_s_reading_not_the_model_s`,
  `test_a_question_followed_by_a_reply_does_not_get_the_reply_s_time`,
  `test_a_window_with_an_offset_is_refused_not_a_crash`, `test_an_answer_does_not_date_the_question`
  (10), `test_an_asked_question_with_an_answer_does_not_get_the_answer_s_time` and
  `test_a_reply_in_response_to_a_quoted_question_does_not_date_the_question` fail on filler 15
  and pass; `test_one_act_with_its_own_time_keeps_it` (4), `test_an_asked_question_alone_keeps_its_time`,
  `test_a_joining_word_after_the_act_s_own_quote_keeps_its_time`,
  `test_a_time_after_the_joining_word_is_not_the_first_quote_s` and the open-range test. Tests
  matching fill, assum, filler, window, stated, time or call: 2,329 passed.
  Free replay of the two spent v5 passes' stored answers (no model call, $0; the v5 phones and
  claims are development data now that v5 is scored), filler 15 against 16 on the same answers:
  only V150 and V068 change, both from tested to untested (no assumption kept); every verdict
  is unchanged (140 unproven, 9 contradicted, 1 supported); false Supported 0 of 113, false
  Contradicted 0 of 88 in R1 and R2, bar 4 (v5 wording) 1 of 62 on both; code-checked 46 to
  44. `make eval`: CI on the PR, numbers in the PR description. Cloud container, Linux x86_64,
  2026-12-06.
- Open: the refusal is broad: it reaches every claim type's clock-time range (a count or a
  call claim with a clock time and "followed by" loses its window too), and so does any
  quoted claim with another act and a reply verb or a "when" clause ("PETROV replied to the
  text REYES sent"); "answered" anywhere stops code's own time row as "replied" already did.
  On code's own stated-range path the open-range exception never applies (its words are only
  the date and time), so such a claim goes untested there. Not read yet, so the first act's
  time still reaches the second: "after" alone joining two clauses ("after SUBJECT-3 sent a
  picture, SUBJECT-2 wrote ..."), since "after 3:38 p.m." is a range of its own; a trailing
  offset ('PETROV wrote "..." a minute after'), since "a minute after a Telegram call" after
  the message's own time is read today; a bare offset with no answer ("read it within a
  minute"), as filler 10 did. Checked on the spent v5 set and the synthetic tests only.
- Affects: capabilities (which claims with a clock time code tests)
- Status doc: pending: section 2 table, step 5 (Assumptions): add "Filler 16 reads no clock time
  from a claim that joins two acts in order (', after which X wrote', 'followed by', 'and
  then'), except an open range from the first act's time, nor gives a quoted message an
  answer answered the answer's time, so such a claim goes untested rather than tested in a
  borrowed window (v5 fidelity audit, V150)." Header "Other
  versions": assumption filler 16.
