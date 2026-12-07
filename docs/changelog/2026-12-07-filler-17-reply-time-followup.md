## 2026-12-07: Filler 17: the act after "after which" gets no range; more second acts read (#285)
- Changed: a follow-up to filler 16 (#283, merged as 39e3fa8), from an eighth Claude review
  round. In `core/audit/assumption_filler.py` (assumption filler 16 to 17):
  - the quoted message after a forward joining word ("after which", "and after that call")
    no longer gets an open range from the first act's time to 6 a.m. the next day. "After"
    writes no end, so any end code chose could fail a true claim whose reply came later
    (false Contradicted). That row is now refused and the act goes untested;
  - a relative clause on a person ('a picture was sent to PETROV, who wrote "..."') starts a
    second act; one on the message ('a text that said "..."') is still the same act;
  - "reached", "phoned" and "dialed" are act verbs, and in a leading "Following a call at
    about 9:10 p.m., PETROV wrote ..." the time is the call's: neither row gets a range, as the
    clock time comes after the second act starts (CodeRabbit on #285);
  - (round 8 let "after that call" keep case01 C11's call row at 10:05 p.m.; rounds 9 to 13
    kept finding wordings where that shortcut gave a later call or picture the first act's
    minute, so round 13 removed it: the call row is refused, as #283 merged it);
  - punctuation the claim puts inside the quote marks ("on my way," / "Got it!") is not part
    of the quote;
  - ninth review round (on #285): "after the" or "following a" starts a second act only before
    an act's noun (call, message, picture, ...), so "the day after the RAID" no longer refuses
    a message's own time; a "that"/"which" clause is the same act again for any noun ('a
    picture that was sent by REYES'), only a "who" clause on a person is a second act; "phoned",
    "dialed" and "reached" count as an act before a reply ('REYES phoned PETROV and PETROV
    replied "..."' no longer gives the reply the call's time); "after the call" names the first
    call as "after that call" does, but only when the first act is a call ('REYES sent a
    picture, after which calls were placed' no longer gives the calls the picture's minute);
  - tenth review round (on #285): only "after the call" and "after that/which call" point back
    to the first call ("after a call from SMITH", "after his call", "after the second call" are
    another call); "phones", "dials" and "reaches" left the verb lists (mostly plural nouns:
    "one of his two phones"); a possessive or a participle can stand before the act's noun
    ("Following REYES's call at ...", "After receiving a call at ..."); a "that" after a verb
    of telling or "so" opens a clause with its own act ('REYES told PETROV that SMITH wrote
    "...");
  - eleventh review round (on #285): "after the call" points back only to a call made or
    taken ("called", "received a phone call"), never "to call him", "the call log" or "a group
    called CREW"; up to three words, a count or "another" may stand before the act's noun
    ("After the 10:05 p.m. call", "Following several messages"); a "that"/"which" clause is the
    same act only when its verb follows at once ('a text that said', 'a picture that was
    sent'), so one with its own subject ('texted PETROV that SMITH sent', 'a picture, which
    PETROV forwarded') is a second act; a space or an ellipsis before the closing mark is not
    part of the quote;
  - twelfth review round (on #285): "that had been sent" is an earlier act again (only
    was/were/is/are may stand between "that" and its verb); "After 9:10 p.m. two messages" is no
    second act (words before the act's noun need a determiner); "reached" is an act only with a
    person or a phone after it, not a place;
  - thirteenth review round (on #285): the "after that call" shortcut is gone (above); a
    picture, file or link after the second act word keeps a quoteless row from the first act's
    time; an all-caps name is no word before an act's noun ("the day after the RAID PETROV
    sent"); "also", "just", "only" or "simply" may stand in a same-act clause ("a text that
    also said"); and C11 stays in the good-answers test as a strict xfail;
  - fourteenth review round (on #285): "that was later forwarded" is a second act ("later"
    moves the act, so it is not among the same-act words); "reached out to PETROV" is an act;
    the whole-day refusal added in rounds 12 and 13 is taken back (it needed more code paths
    than this PR covers; see Open).
- Where: PR #285
- Verified: round 14: 1 new test (2 cases), failing on b404121; filler tests 921 passed, 1
  xfailed; `make eval` and the free v5 replay identical to round 8. Round 13: 3 new or flipped tests (6 cases) and the C11 call test flipped, all
  failing on 8b63064; filler tests 920 passed, 1 xfailed (C11, strict); `make eval` and the
  free v5 replay identical to round 8. Round 12: 3 new tests (4 cases), all failing on 1f97b8b; filler tests 915 passed;
  `make eval` and the free v5 replay identical to round 8. Round 11: 3 new tests (13 cases), all failing on 11265d2; filler tests 911
  passed; `make eval` and the free v5 replay identical to round 8. Round 10: 3 new tests (9 cases) in `tests/test_fill_quotes.py`, all failing on
  10b33d3; `test_c11_s_open_range_is_left_untested` now pins every check the good-answers test
  made for C11; filler tests 898 passed; `make eval` and the free v5 replay identical to round
  8 (only V150, V068 change against filler 15; no verdict changes). Round 9: 4 new or widened tests (18 cases) in `tests/test_fill_quotes.py`, 6 of
  them failing on the round 8 head 04dc44a, and the restored "next to" / "at once" test; filler
  tests 887 passed; full suite less case02 passed except 16 encryption and recovery-key tests
  that need sqlcipher3, which this container lacks (CI runs them); `make eval` and the free v5
  replay identical to round 8. Round 8: 9 new or changed tests in `tests/test_fill_quotes.py` and
  `tests/test_assumption_filler.py` fail on main 39e3fa8 and pass. Tests matching fill,
  assum, filler, window, stated, time or call: 2,364 passed. `make eval` unchanged from main
  (case01 model-free 1.00, unreviewed 0.70 report only, case02 0.90 aggregate, false supported
  0; the model-free eval uses the signed assumption spec, so the C11 change does not reach
  it). Free replay of the two spent v5 passes' stored answers ($0, no model call): against
  filler 15 only V150 and V068 change, as with filler 16; every verdict is unchanged.
  Cloud container, Linux x86_64, 2026-12-07.
- Open: a model-filled claim shaped like case01 C11 now loses the record_time FAIL its key
  expects (a lost catch on the model path; `test_c11_s_open_range_is_left_untested` pins it)
  and leaves the message and the call untested (the signed C11 key carries an open range "after the 10:05 p.m. call" to 05:59 the next day);
  testing it safely needs a check that fails only on a record before the first act, which no
  check has today. The filler 16 entry's Open gaps still hold. A claim that quotes nothing and
  ends with "after a text from SMITH" or "upon receiving the message" now leaves its call or
  picture row untested (the safe side; before #285 it was timed). An object relative clause
  ('a picture that REYES sent') is refused the same way. Older gap, not fixed here: a
  whole-day range still dates both acts, so in 'At 11:50 p.m. on March 19 ..., after which
  PETROV wrote "..."' a model range of all of March 19 for the reply could fail a true claim
  whose reply came after midnight; a fix must cover the model path and code's tied-event day
  (`_stated`), and a claim that quotes nothing loses its first act's day row.
- Affects: capabilities (which claims with a clock time code tests)
- Status doc: pending: section 2 table, step 5 (Assumptions): in the filler 16 sentence, drop
  "except an open range from the first act's time" (the act after the first gets no range).
  Header "Other versions": assumption filler 17.
