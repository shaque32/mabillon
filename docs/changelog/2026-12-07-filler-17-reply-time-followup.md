## 2026-12-07: Filler 17: the act after "after which" gets no range; more second acts read (#PR)
- Changed: a follow-up to filler 16 (#283, merged as 39e3fa8), from an eighth Claude review
  round. In `core/audit/assumption_filler.py` (assumption filler 16 to 17):
  - the quoted message after a forward joining word ("after which", "and after that call")
    no longer gets an open range from the first act's time to 6 a.m. the next day. "After"
    writes no end, so any end code chose could fail a true claim whose reply came later
    (false Contradicted). That row is now refused and the act goes untested;
  - a relative clause on a person ('a picture was sent to PETROV, who wrote "..."') starts a
    second act; one on the message ('a text that said "..."') is still the same act;
  - "reached", "phoned" and "dialed" are act verbs, and a leading "Following a call at about
    9:10 p.m., PETROV wrote ..." gives the time to the call, not the message;
  - "call" in "after that call" names the first act, so case01 C11's call row keeps 10:05
    p.m. (filler 16 refused it, against its own docstring);
  - punctuation the claim puts inside the quote marks ("on my way,") is not part of the quote.
- Where: branch claude/project-thread-pe8xn9
- Verified: 9 new or changed tests in `tests/test_fill_quotes.py` and
  `tests/test_assumption_filler.py` fail on main 39e3fa8 and pass. Tests matching fill,
  assum, filler, window, stated, time or call: 2,364 passed. `make eval` unchanged from main
  (case01 model-free 1.00, unreviewed 0.70 report only, case02 0.90 aggregate, false supported
  0; the model-free eval uses the signed assumption spec, so the C11 change does not reach
  it). Free replay of the two spent v5 passes' stored answers ($0, no model call): against
  filler 15 only V150 and V068 change, as with filler 16; every verdict is unchanged.
  Cloud container, Linux x86_64, 2026-12-07.
- Open: a model-filled claim shaped like case01 C11 now leaves the message untested (the
  signed C11 key carries an open range "after the 10:05 p.m. call" to 05:59 the next day);
  testing it safely needs a check that fails only on a record before the first act, which no
  check has today. The filler 16 entry's Open gaps still hold.
- Affects: capabilities (which claims with a clock time code tests)
- Status doc: pending: section 2 table, step 5 (Assumptions): in the filler 16 sentence, drop
  "except an open range from the first act's time" (the act after the first gets no range).
  Header "Other versions": assumption filler 17.
