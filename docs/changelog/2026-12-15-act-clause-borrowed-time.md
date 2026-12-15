## 2026-12-15: An "after X verbed" clause is a second act, so no row borrows its clock time
- Changed: assumption filler 18 to 19 (`core/audit/assumption_filler.py`). The fidelity
  validation thread found a borrowed clock time on filler 17: a clause with its own subject and
  past verb after "after" or "before" ('at about 4:00 p.m., after SUBJECT-2 requested a ride,
  the SECOND PHONE received ...', v5 V025; '"You there?" at 9:05 a.m. ..., about 17 minutes
  after SUBJECT-2 left the group', Android 13 D063) was not read as a second act, so a row with
  no quote (the ride request, the leave) kept the other act's time. `_SECOND_ACT_RE` now reads
  such a clause as a second act. The subject is a pronoun, up to four capitalized words or
  "the" and one word, and the verb is a past form ending in -ed or a common irregular one.
  "the day after the RAID PETROV sent" and "after the meeting PETROV wrote" stay one act. A
  quoted row keeps the time when its quote is in the main clause around one such clause set
  off by commas after every clock time (`_main_clause_quote`). The colon of "9:05" and the dots
  of "a.m."/"p.m." no longer end a quote's clause (`_CLAUSE_END_RE`), so D063's quoted message
  keeps its own time. Also from the fidelity validation: a refusal reason that quotes a word
  code read in lower case now shows it as the claim writes it (`_as_written`), not re-cased
  ("'november'" for "November", Android 13 D106). It covers the words before a count's clause,
  a count's extra word, a limit on "exchanged", the words a claim states beyond its checks, an
  app alias, a plain-word app and the wider-app and ambiguous-alias refusals. Reasons only; no
  assumption changes.
- Where: local only (patch for a PR after #287; the branch is held by #287)
- Verified: new tests in tests/test_fill_quotes.py (both claims; three more act-clause wordings
  refused; three one-act wordings kept); re-cased reasons in tests/test_fill_calls.py and
  tests/test_assumption_filler.py (each fails before the fix); targeted filler tests pass. Free replay of stored
  filler answers (no model call, cloud container, 2026-12-15) against #287's head: only v5 V025
  changes, code_checked to untested. Its event row is now refused (it borrowed the time), so
  SUBJECT-2 is tied to nothing and the claim is dropped. Verdict stays unproven, as gold says.
  0 false supported or contradicted on all three phones. `make eval` identical to main. Replay
  gains and losses on v5 are regression evidence only; v6 is the first honest measure.
- Open: the subject and verb lists are fail-open for other wordings (a lowercase subject of
  two or more words, an irregular verb not on the list); an "until", "since" or "while" clause
  is not read.
- Affects: performance (fidelity: fewer borrowed clock times; one v5 claim loses coverage)
- Status doc: pending: in the assumption filler section, change "filler 18" to "filler 19" and
  add "an 'after/before X verbed' clause is a second act, so a row with no quote keeps no
  clock time".
