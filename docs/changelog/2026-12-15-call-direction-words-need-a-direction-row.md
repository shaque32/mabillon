## 2026-12-15: Words that say which way a call went need a row that reads the direction (#312)
- Changed: assumption filler 22 to 23 (`core/audit/assumption_filler.py`). The claim extraction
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
  ("PETROV phones REYES"); "by" right before a side the claim names or a pronoun anywhere in
  the claim ("had been by ORLOV", "was one by Item 1", "by him"), "call(s) of" right before a
  side ("the call of ORLOV with DIAZ"), and an arrow or "<"/">" between two sides ("ORLOV ->
  DIAZ", "ORLOV→DIAZ") (`_call_placed_by`, Grok review on 3f4f197); a side written as a
  number ("by (718) 555-0111", "the call of 718-555-0111") or as a side's line ("by the phone
  number of ORLOV", "the call of the cell phone of ORLOV") counts as the side, and "by his" as
  a pronoun (Grok review on 3c3794a). "by phone", "by
  WhatsApp" and "a call of two minutes" stay plain. "prior to", "up to" and "made/placed
  between" stay plain. No rules,
  contracts, schema or check changed.
  Then, after Grok's third round (verdict "Needs Shayan"; Arsh, 2026-12-15: Grok's fix prompt is
  for Claude Code to apply), the gate is inverted: beside a call row with no caller row, a word
  may stand only if it is on `_CALL_FREE_WORDS`, a closed list of words that say when, how long,
  how many, or which record or app, never who (209 words: the plain words less the direction
  words above and "by", "of", he, she, him, her, hers, his, own, other, another, party, via,
  using, and the say/tell/ask verbs). "by phone/telephone" and "on/over the phone" are read as
  one form first. Any arrow, "<", ">" or guillemet is unread too (`_SIDE_SYMBOL_RE`). A word
  added to `_PLAIN_WORDS` later does not join the list on its own.
  Also: `make eval` now runs `make eval-signed-cases`, case03 to case06 on their signed
  assumption sheets, model-free with no expert, scored report only against their signed gold
  (not gated, about 15 s). Before, `make eval` ran case01 and case02 only, so three wrong
  checked Supported on case03 showed nowhere (validation overseer, 2026-12-15).
- Audit of the closed list for a call row with no direction row (validation overseer,
  2026-12-15; `_CALL_FREE_WORDS` above now also drops "by" and "of"). Kept plain, because none says who placed a call or how it ended:
  - Call words: call, calls, spoke, speak, speaks, spoken, talk, talks, talked; "exchanged",
    "conversation", "chatted" only beside a count of both sides; "between", "with", "their".
  - Length words, only beside a tested length: lasted, lasting, lasts, length, duration, long,
    connected ("connected to X" leaves "to" unread).
  - Record words: log, logs, logged, record, records, recorded, entry, contain, hold, phone,
    telephone, number, line, app, account (where the call sits, not which way it went).
  - Time, date, zone, article, pronoun and joining words; "by" alone (the verbs it could join,
    placed, made, called, received, are all unread here, and "a call by X" is caught above).
  - Message verbs (told, said, asked): they state a message act, which a call row never
    passes; a claim that quotes a message needs its sender row. The verbs send, sends,
    sending, sent, texted, texting, messaged, wrote, write, writes, writing and written are
    plain beside a call row only when a row that reads messages stands beside it (a quote's
    row, or a count or absence not on calls alone): "ORLOV sent DIAZ a call" passed on the
    time row (overseer probe on 5eb8860). They are read before apps are blanked, since
    "texted" also names the phone's messages app.
  - "received", "receive", "receives", "receiving" were already plain only beside a direction
    row. Never plain, so they already kept an event: returned, back, missed, declined,
    rejected, tried, attempted, reached, got, took, picked (up), voicemail, left, hung (up),
    ended, failed, unanswered.
  - Relative pronouns and side nouns (Claude duet on 628ede1): "whose" is off the list and
    read as a possessive ("ORLOV, whose call with DIAZ" and "the one whose call" passed on the
    time row alone). A pass over the rest: who, whom, which, that, one, line and contact stay,
    since none owns the call, and a verb or preposition right beside a side is held by the
    side-link rule (`_unlinked_side_words`) whatever word it follows. Twelve relative-pronoun
    wordings run on case03: all hold but "ORLOV was the one that had the call with DIAZ",
    which says nothing of who placed it. Two tests (both fail on 628ede1), the closed-list test
    pins "whose", and one test pins a message row reading the message verbs. Free replay (663
    claims) against 628ede1: no change; `make eval` the same.
  - Call verbs on the list (Claude duet on 162406d, overseer run 11): "The call ... was with
    DIAZ, whom Item 1 also phones" and "..., whom the user phones" passed on DIAZ's incoming
    call, as device sides ("Item 1") were not sides for the side-link rule and "phones" was on
    the list. One pass over the list for words that can be call verbs: "phones" and "dm" are
    off it (mostly verbs beside a call); "contact", "text", "message" and "line" stay as
    nouns, and a call verb (call, phone, ring, dial, contact, text, message, dm, any form)
    after a subject that is no side (who, whom, he, she, they, I, we, you, user, owner, with
    up to two words such as "also" or "often" between) is read as saying who called; "which"
    and "that" are left out, as they stand before nouns ("that call"). A device side is now a
    side for the side-link rule, with its own neutral words: "the", "on", "in", "of" before it
    ("the TARGET PHONE", "on Item 1") and record verbs after it ("logged", "recorded",
    "shows"). The verb right after a blanked side may now have up to two such words before it.
    Five probe wordings (four fail on 162406d), two device controls kept, a unit test each for
    device sides and for "also calls" beside a count row (both fail on 162406d), and the
    closed-list test pins the pass. Free replay (663 claims) against 162406d: no change (with
    device sides but no device words, four already-unproven claims gained an event:
    ios15 B05, B33, B39, v5 V081 "the TARGET PHONE had/logged ... calls"); `make eval` the same.
  - A side's own call as a possessive, as a class (Claude duet on d5c08af, overseer run 14):
    "ORLOV‘s call" (left quote), "ORLOV´s" (acute), backtick, prime and fullwidth
    apostrophes passed, and so did six list words between the possessive and "call" ("ORLOV's
    late night eastern time cell phone call"). Every apostrophe-like mark right after a word now
    reads as an apostrophe, once, before anything reads the claim (`_apostrophes`); the bare
    "s" left by a possessive is off the list (no other contraction leftover is on it); and a
    possessive reads its call anywhere in its clause, up to a clause-ending mark (not the dots
    of "a.m."/"p.m."), with no word cap. Eight probe wordings (all fail on d5c08af), the closed
    list pins "s". Free replay (663 claims) against d5c08af: no change; `make eval` the same.
  - "who's call" and "it's call" (Claude duet on 76f98b2): a contraction (who's, it's,
    there's, that's, here's, what's, where's, he's, she's) right before "call" in its clause,
    with no article or determiner between, is read as a misspelt possessive; "it's a call" and
    "who's the caller" stay contractions. "it's" is off the closed list. Four probe wordings
    (all fail on 76f98b2). Free replay (663 claims) against 76f98b2 + main ea8aec5: no change.
  - A closed list of whole sentence shapes (validation overseer, 2026-12-20): every review round
    found a new way to say who placed a call with words each on the closed list. Beside a call
    row with no caller row, the claim is now also read as a shape (each side S, named app A,
    tested length L, count N; every time frame taken out), and a shape not on the list
    (`_DIRECTION_FREE_SHAPES_RE`: "S had/logged N calls with S" or "between S and S", "S
    spoke/talked with S", "S and S had a call", "S and S spoke by phone", "S and S were on a
    call", "on S, a call with S", "the call between S and S was/lasted L", each optionally
    after "On S," naming the phone) keeps a core event. The shape is named as the reason only
    when no word is; the word and side rules stay underneath. The shapes cover every
    direction-free wording the tests already pinned. Of the 279 replayed claims that fill
    rows, six reach this gate, all on the list. Five probe
    wordings fail on 7a6b5f6 ("an app call", "a call on the app", "a messenger service call",
    "..., a Friday", "in the Pacific zone"); the overseer's probe on 7a6b5f6 drops from 18
    findings to 9 (the other 9 are the zone and weekday words #332 holds). Free replay (663
    claims) against 7a6b5f6: no change; `make eval` the same.
  - The rule for a side's own call is now the shape list, an allow-list that fails closed
    (Shayan's decision on #312, 2026-12-20, "Send the rewrite"): beside a call row with no
    caller row, a call claim reads as a call between both sides only in one of the listed
    shapes; any other clause, whatever possessive, pronoun, apostrophe mark or words it uses,
    keeps a core event and stays unproven. The possessive and contraction branches of
    `_CALL_DIRECTION_PHRASE_RE` no longer hold any claim: with that whole pattern matching
    nothing, every end-to-end wording in tests/test_call_direction_words.py still holds (only
    the unit tests that pin the reason text change). They stay to name the reason an expert
    reads ("'s call") and are not the rule. A test builds the possessive from its parts (8
    apostrophe marks, a bare apostrophe, his/her/its/whose/who's/it's, 0 to 6 words between,
    with and without a closing full stop: 350 claims on case03) and runs each with the pattern
    on and off; all 700 hold. With the shape list also opened, 196 of the "off" runs would pass,
    so the shape list is what holds them. Round-1 wordings ("ORLOV' call", "... was ORLOV's")
    added end to end.
  - Quoted words beside call rows with no row that reads a quote are a part no check reads
    (Claude duet on dc4c5a6): both lists read the claim with its quotes blanked, so 'ORLOV
    had a call with DIAZ at about 11:40 p.m., "his call"' and 'ORLOV had a "ORLOV's" call
    with DIAZ ...' passed on the time row alone (on main too). Any quoted span now keeps a
    core event there; a quote beside a row that reads a quote is read as before. Five
    wordings end to end on case03 (each failing on dc4c5a6); the BETWEEN, SPOKE and FREE
    controls still pass. Free replay (663 claims) against dc4c5a6: no change.
  - Each quoted span is read apart (Claude duet on 3ef246f): a row that reads part of a quote
    leaves the rest unread, so '... spoke by phone at about 11:40 p.m., "ORLOV called DIAZ.
    same. bring them thurs"' beside a sender row reading "same. bring them thurs" keeps a core
    event (it was SUPPORTED, on main too). Every case-folded occurrence of a row's quoted
    words is blanked inside each span; any letter or digit left is a quoted phrase no row
    reads. A quote that is exactly a row's words reads as before. Four wordings end to end on
    case03 (each failing on 3ef246f) and a whole-quote control that stays SUPPORTED. Free
    replay (663 claims) against 3ef246f: no change.
  - The per-span read fails closed (Claude duet on 1d93e2b): a letters-or-digits test let a
    symbol no row reads pass ('"same. bring them thurs 🔫"', '"... $$$"', an arrow),
    and a quote of a symbol alone ('"→"') passed on the time row at 1d93e2b where 3ef246f held
    it. `_quote_left_unread` now leaves only whitespace, the claim's own `. , ; : ! ?` and a
    lone dash or apostrophe: anything else in a span, once the rows' words are blanked, keeps
    a core event, and so does any span no row reads. One occurrence of one row's words is read
    per span (shared with #354): a quote writing them twice holds. Six wordings end to end on
    case03 (each failing on 1d93e2b); a whole-quote control, also with its comma inside the
    closing mark, stays SUPPORTED. Free replay (663 claims) against 1d93e2b: no change (0
    verdict or tier moves, X6 0).
  - One quote read for every claim, with a guard (Claude duet on 5db49b6, the third return;
    overseer ruling): `_unquoted` pairs quotes on text whose leads ("reading", "that read",
    "the two", "displayed as", "the records show") are already blanked, so a straight quote
    glued to one ("reading'ORLOV called DIAZ'") was blanked but never read, and the claim was
    SUPPORTED on the time row (on main 30970e5 too, also for a message claim's second quote,
    '..., reading'with the cash''). `unread_words` now reads the union of the spans the
    claim's text pairs and the spans `_unquoted` pairs, in every claim the fill step reads
    (it passes the tested rows' quotes; #354's separate read in the fill step is folded into
    it). A runtime guard keeps a core event for any character `_unquoted` blanks outside a
    read span: a tripwire for future drift, which no input reaches today (both come from the
    same string); a test pins that it fires. Away from call rows a party's name in quotes is skipped, as before. "?" and "!"
    no longer pass inside a quote beside the rows' words: they change what a message says.
    Tests built from parts: 8 blanked leads x glued, spaced or colon, on call claims (time
    row, and time and sender rows) and message claims (sender and time rows); the glued forms
    fail on main. Free replay (663 claims) against 5db49b6 and against main 30970e5 (#312's
    own moves only): no change, X6 0; dropping "?" and "!" moved nothing.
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
  - Grok review on 3f4f197: nine more case03 wordings end to end, each failing first ("had been
    by ORLOV", "was one by ORLOV", "was one by Item 1", "the call of ORLOV with DIAZ", and
    →, ->, =>, >, < between the sides), all held; control "The call between ORLOV and DIAZ
    was at about 11:40 p.m." still code-SUPPORTED. Free replay (three phones, X6 stored answers)
    and `make eval`, including the signed sheets, identical before and after this fix.
  - Grok review on 3c3794a: 13 more wordings (numbers with "(", dashes or dots after "by" or
    "call of", "by/call of the phone number/number/cell phone/line/mobile/telephone/phone of
    ORLOV", an arrow before a number), each failing on 3c3794a, all held; the BETWEEN control
    still SUPPORTED. Replay and `make eval` identical again. Left plain, as Grok suggested: a
    dash between sides ("ORLOV—DIAZ", also a range) and "It was ORLOV." (no call word).
  - Grok review on 0c6cfa4 (closed list): every Grok wording from the three rounds (39 claims
    on case03) held, including two-word line nouns ("by the cell number of ORLOV"), a pronoun
    after a line noun ("by the line of his") and bracketed or quoted sides ("by [ORLOV]"), plus
    four no list named ("ORLOV (the caller)", "the call ORLOV initiated", a guillemet, "on
    behalf of ORLOV"); "call between", "spoke by phone", "spoke on the phone" and "had a call
    ... (EDT); they spoke by telephone" still code-SUPPORTED; the list holds no direction word,
    "by", "of" or a pronoun of one person. Free replay (663 claims: v5, Android 13, iOS 15 and
    X6) and `make eval`: no verdict and no assumption change against 0c6cfa4, alone and on top
    of rules 0.8.0 rev 2 (draft, not signed). One older unit test now also lists "of" among the
    unread words of "PETROV placed a call of about two minutes to REYES".
  - Overseer probe on 5eb8860 (23 of 25 wordings held): "ORLOV sent DIAZ a call" (and sends,
    texted, wrote, messaged) passed on the time row; each is a test now, failing on 5eb8860. A
    side's own call with a clock time or date between ("ORLOV's 9:05 p.m. phone call") held on
    the real path when the time is the kept range, but a kept range the model writes long
    ("11:40 p.m. phone call with DIAZ was on March 9, 2026", or one that holds "ORLOV's") was
    blanked whole and took "call" from the possessive: two tests, failing on 5eb8860. The
    side's own call is now also read on the claim's own words, with up to five words of any
    kind (none of them "call") between. Free replay (663 claims) against 5eb8860: no verdict,
    tier or assumption change; `make eval` the same (case01 1.00, case02 0.90, case03 0.71
    with the same 3, case04 0.69, case05 0.67, case06 0.62).
  - Overseer re-probe on 8ba3c38 (39 of 40 held): "A 9:05 p.m. call, ORLOV's, with DIAZ", a
    side's possessive standing alone and closed by punctuation, passed. Any possessive that a
    punctuation mark, a closing bracket or the end follows is now unread beside a call row
    with no caller row, wherever it stands (contractions such as "it's" excepted). Three
    tests (alone, bracketed, at the end), failing on 8ba3c38. Free replay (663 claims) and
    `make eval`: no change.
  - Claude duet review on be8aeb3 (Blocking 1): "A call into DIAZ was at about 11:40 p.m. ..."
    passed on the time row alone; "into" and "onto" name who received the call. Both are off
    the closed list, and so is "for" ("a call for DIAZ"), which stays plain only right before
    a length ("for about two minutes"). Tests: into, the call into, onto, for (3 fail on
    be8aeb3), plus in to, through to, over to, unto and toward, which already held; the
    closed-list test pins all of them. Free replay (663 claims) against be8aeb3: no change.
  - Overseer probe run 4 on 0fa1047 (20 wordings through the real filler on case03): "ORLOV
    did the phone call with DIAZ" and "a call at / on / through DIAZ" passed on the time row
    alone. Fixed by structure, not by pattern: beside a call row with no caller row, the word
    right before and right after each side must be a neutral link (with, and, between, a noun
    such as number or account, a shared verb such as spoke or had, a length word such as
    lasted or for), punctuation, a possessive or the claim's start or end; any other word
    holds the claim. 14 probe tests (4 fail on 0fa1047, the rest already held) plus a unit
    test of the link rule. Free replay (663 claims) against 0fa1047: no verdict, tier or
    assumption change; `make eval` the same.
  - Overseer real-path probe on 47377c6 (18 wordings, among them sending verbs and hedges away
    from the sides): 16 Unproven; 13 of the 18 were Supported on main 34a5f70, so this PR
    closes 11 false Supported of that kind (synthetic wordings, not a replay). The other two,
    also Supported on main: "spoke on the phone for hours" (the call lasted 112 seconds) and "DIAZ had it
    second". A length unit with no number before it ("for hours", "for minutes and minutes",
    "an hours-long call", "for days") and a bare "second" are now words no check reads, in
    every claim. Five tests (3 fail on 47377c6) plus a unit test. Free replay (663 claims)
    against 47377c6: no change; `make eval` the same.
  - Overseer real-path probe on 4ca3555: "spoke on the phone at about 11:40 p.m. ... until
    morning" and "... through the night" passed on the time row alone (the call lasted 112
    seconds). A span word (until, till, through, throughout, since) that the kept window text
    does not hold is now a word no check reads, whatever follows it; inside the kept window
    ("From March 9 through March 14, 2026") it is blanked with the window first. Four tests
    (3 fail on 4ca3555). Free replay (663 claims) against 4ca3555: no change. 21 of the 663
    use a span word: the date ranges whose window kept them (X6 R016, R030, R041) and the
    quoted ones (R010, R022) stay as they were; the rest propose nothing. `make eval` the same.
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
    signed case03 C04's sheet holds a time row only; on main since rules 0.8.0 (#316) C04
    waits for an expert (unproven, = gold) because it names the stipulated owner; that is the
    rules, not this gate.
  - Claude duet on 7a6b5f6, finding 1: "ORLOV, who's one call with DIAZ ...", "the one who's
    one call with", "who's that call with" and "Item 1 and it's one call with" are held by the
    sentence-shape list (1d1d79c); four PROBE tests pin them.
  - `make eval` identical to main. v5 replay results are regression evidence only.
  - `make eval-signed-cases` on this branch (cloud container, 2026-12-20; re-read at 0eb1ed5,
    level with main 0547d25, rules 0.8.1, and at d44fd02; the same figures on main ea8aec5,
    rules 0.8.0): case03 accuracy 0.71,
    case04 0.54, case05 0.52, case06 0.50, 0 false supported each, the same as main. Before
    rules 0.8.0 (#316) it printed case03 0.71 with 3 false supported (C03, C04, C17), case04
    0.69, case05 0.67, case06 0.62.
- Open: "of" before a length ("a call of two minutes") is now unread beside a call row with no
  caller row (safe side; no replayed claim used it). A span word outside the kept window holds every
  claim, so "spoke through WhatsApp" now keeps an event (safe side, a lost code check; no
  replayed claim used it). Under rules 0.8.0 (signed, #316) every
  call claim naming a stipulated owner already needs an expert's acceptance; the shape list
  (with the word list beneath it) is what holds claims that name only phones, numbers or people
  with no device_owner stipulation.
  Claims about a call that state its direction now need a caller row to be code-checked;
  the caller forms code reads ("X placed a call to Y", "X called Y") make one, but "the call from
  A to B" and "A's call to B" are not caller forms yet (a separate PR with its own replay will
  add them; that only adds a row that reads direction). A timing claim about a call with only
  the phone's side and the other party ("Item 1 ... to DIAZ") gets no caller row while the
  phone's owner is not one of the time row's parties.
  Signed case03 C04's sheet still holds a time row and no caller row; under rules 0.8.0
  (merged, #316) it and C03 and C17 wait for an expert, so `make eval-signed-cases` shows 0
  false supported; this PR does not change that.
- Affects: capabilities (fewer code-checked call claims; none of the probed wordings passes
  wrongly, though reviews kept finding new ones through 162406d);
  customer-facing claims unchanged; no privacy or performance change.
- Status doc: pending: in the assumption filler section, change "filler 22" to "filler 23" and
  add "beside a call row with no caller row, words that say which way the call went keep a
  core event (an expert carries the direction); beside such a row a call claim is
  code-checked only in one of a closed list of direction-free sentence shapes
  (`_DIRECTION_FREE_SHAPES_RE`), and any other sentence keeps a core event; only a closed list
  of direction-free words may stand there (`_CALL_FREE_WORDS`), a word beside a side must be a
  neutral link, and quoted words a row does not read keep a core event; in every claim, a
  length unit with no number, a bare "second" and a span word (until, through, since) outside
  the kept window are words no check reads". In "Merge gate (model-free, `make eval`)", after
  the case02 sentence add "case03 to case06 also run on their signed sheets, model-free
  with no expert, report only (not gated); 0 false supported in each." In the "5. Assumptions"
  row, replace "though added sentence punctuation (. , ; : ! ? or a lone dash or apostrophe)
  does not (filler 22, #354)" with "though added sentence punctuation (. , ; : or a lone dash
  or apostrophe) does not; a ? or ! inside the quote holds the claim (filler 22, #354; filler
  23, #312)".
