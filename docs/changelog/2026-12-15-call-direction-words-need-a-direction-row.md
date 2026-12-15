## 2026-12-15: Words that say which way a call went need a row that reads the direction (#312)
- Changed: assumption filler 18 to 19 (`core/audit/assumption_filler.py`). The claim extraction
  validation (X6, 2026-12-15) found a wrong code-SUPPORTED on main: case03 R009, "The call from
  Item 1 to DIAZ was placed at about 11:40 p.m. on March 9, 2026.", typed timing. The model gave
  one time row for a call with DIAZ and no direction row. The time check passed on DIAZ's
  INCOMING call at 23:39 EDT; the outgoing call was at 7:40 p.m. local (signed gold C04's
  planted trap, gold unproven). Rule 3e (a communication claim needs a caller) never applies to
  a timing claim, and the words that say which way a call went were on the closed list of words
  a check reads (`_PLAIN_WORDS`) whether or not any row read them.
  Now, beside a row that tests a call and no row that reads its direction (`caller`), these
  are a part no check reads, so the claim keeps a code-made core event an expert carries
  (`_CALL_DIRECTION_WORDS`, `_CALL_DIRECTION_PHRASE_RE`): to, from, placed, place, places,
  placing, made, make, makes, making, outgoing, incoming, called, calling, phoned, phoning,
  dialed, dialled, rang, contacted, contacting, answered; a side's own call ("ORLOV's call",
  "REYES' call", "his/her/its/my/your/our call", "the call was REYES's"; not "their call",
  "there's a call" or the phone's "call log/history/records"); "a call ... by X" (not "by
  phone"); a call verb after a helper ("did call", "would phone") or right after a side
  ("PETROV phones REYES"). "prior to", "up to" and "made/placed between" stay plain. No rules,
  contracts, schema or check changed.
- Audit of the closed list for a call row with no direction row (validation overseer,
  2026-12-15). Kept plain, because none says who placed a call or how it ended:
  - Call words: call, calls, spoke, speak, speaks, spoken, talk, talks, talked; "exchanged",
    "conversation", "chatted" only beside a count of both sides; "between", "with", "their".
  - Length words, only beside a tested length: lasted, lasting, lasts, length, duration, long,
    connected ("connected to X" leaves "to" unread).
  - Record words: log, logs, logged, record, records, recorded, entry, contain, hold, phone,
    telephone, number, line, app, account (where the call sits, not which way it went).
  - Time, date, zone, article, pronoun and joining words; "by" alone (the verbs it could join,
    placed, made, called, received, are all unread here, and "a call by X" is caught above).
  - Message verbs (sent, wrote, texted, messaged, told, said, asked): they state a message act,
    which a call row never passes; a claim that quotes a message needs its sender row.
  - "received", "receive", "receives", "receiving" were already plain only beside a direction
    row. Never plain, so they already kept an event: returned, back, missed, declined,
    rejected, tried, attempted, reached, got, took, picked (up), voicemail, left, hung (up),
    ended, failed, unanswered.
- Counts of calls one side placed ("called B at least three times", "placed three calls to B")
  were and stay refused by the count's own reader (`count_op`: the count check counts both
  directions); a new test pins four such wordings.
- Where: PR #312 (branch claude/project-thread-c8s1lx)
- Verified: in the cloud container, 2026-12-15.
  - New tests/test_call_direction_words.py: R009 with its exact words on case03 (the time check
    passes on the incoming Call Log!10, and the claim stays unproven); a direction-free control
    ("ORLOV and DIAZ spoke by phone at about 11:40 p.m.") still code-SUPPORTED; "DIAZ's call
    with ORLOV" held. R009 and the possessive test fail on main. Unit tests on the word gate,
    including v5 V063's wording shape, "answered PETROV's call", "a call by", "dialed", and
    three direction-free controls, plus the Claude review's wordings on #312. Older tests that
    pinned direction words as plain beside a call row with no caller row now give the caller
    row's "direction" or direction-free words (five), or leave the new event aside where they
    test something else (tests/test_call_parties.py; the demo's D03, a communication claim
    already unproven by rule 3e, now carries the event beside the accepted agent row).
  - Free replay of stored filler answers (no model call): v5, Android 13 and iOS 15 development
    runs: one verdict changes, v5 V063 "The SECOND PHONE's call log records its outgoing call
    to (919) 579-4674 at 5:40 p.m. ..." supported to unproven (gold supported; right before only
    because the passing row happened to be outgoing). 7 more claims gain an event and were
    already unproven. 0 false supported or contradicted. X6 stored answers (257 proposals, 238
    with answers): R009 supported to unproven; 4 correct supported lost, all right only by
    luck: case03 R014, case05 R008, case06 R016 ("The <date> call from A to B lasted about N
    minutes"), case06 R034 ("VARLOW's call to PELLOQUIN was made at about 3:15 a.m."); 6
    communication claims gain an event and were already unproven.
  - Signed assumption sheets case03 to case06, model-free: every verdict identical to main
    (signed sheets propose their rows directly and do not pass through this gate). Note:
    signed case03 C04's sheet holds a time row only, so the model-free run still gives C04
    code-supported against its gold unproven, as on main; that is the sheet, not the filler.
  - `make eval` identical to main. v5 replay results are regression evidence only.
- Open: claims about a call that state its direction now need a caller row to be code-checked;
  the caller forms code reads ("X placed a call to Y", "X called Y") make one, but "the call from
  A to B" and "A's call to B" are not caller forms yet (a separate PR with its own replay will
  add them; that only adds a row that reads direction). A timing claim about a call with only
  the phone's side and the other party ("Item 1 ... to DIAZ") gets no caller row while the
  phone's owner is not one of the time row's parties.
- Affects: capabilities (fewer code-checked call claims, no wrong ones from this path);
  customer-facing claims unchanged; no privacy or performance change.
- Status doc: pending: in the assumption filler section, change "filler 18" to "filler 19" and
  add "beside a call row with no caller row, words that say which way the call went keep a
  core event (an expert carries the direction)".
