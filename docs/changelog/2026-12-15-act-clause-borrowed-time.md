## 2026-12-15: An "after X verbed" clause is a second act, so no row borrows its clock time (#303)
- Changed: assumption filler 24 to 25 (`core/audit/assumption_filler.py`; renumbered at each merge of main, after #311, #354, #312 and #332 took 21 to 24). The fidelity
  validation thread found a borrowed clock time on filler 17: a clause with its own subject and
  past verb after "after" or "before" ('at about 4:00 p.m., after SUBJECT-2 requested a ride,
  the SECOND PHONE received ...', v5 V025; '"You there?" at 9:05 a.m. ..., about 17 minutes
  after SUBJECT-2 left the group', Android 13 D063) was not read as a second act, so a row with
  no quote (the ride request, the leave) kept the other act's time. `_second_act_at` now
  reads such a clause as a second act (`_AFTER_CLAUSE_RE`, `_after_clause_act`). The subject is
  a pronoun, up to four capitalized words or "the" and one word, and the verb a past form
  ending in -ed or a common irregular one. The clause counts only when it trails an act verb the
  claim already wrote (D063), or when a comma closes it before any quote or clock time and the
  words after that comma hold an act or reply verb (V025). So "the day after the RAID PETROV
  sent", "Shortly after the RAID PETROV wrote" and "after Mass PETROV wrote" stay one act, as
  does one followed by an appositive ("..., his brother."); "The day after SUBJECT-2 left the
  group, SUBJECT-3 wrote ..." is two. A quoted row keeps the time when its quote is in the main
  clause around one such comma-set clause after every clock time (`_main_clause_quote`); a
  comma-set "after which" or "after that" is never that clause, and a quote inside the clause is
  the clause's act and keeps no time (`_in_after_clause`). That is one fail-closed rule for
  every position of the clause, and for every clause opener on a list (after, before, until,
  till, since, because, while, whilst, as, once, when, whenever, although, though, unless,
  whereas, upon, "by the time", "the moment/minute/instant", "prior to"), read as the word
  alone, whatever subject and verb follow ("after PETROV quickly texted", "after PETROV's
  brother texted", "after PETROV and his brother texted", "by the time PETROV had already
  texted"); an opener a clock time follows ("after about 9:10 p.m.") opens no clause, and
  neither does an "as" that names a quote ('displayed as "Josh Hickman,"'). The gap from the
  opener to the quote fails closed (`_gap_ended`): the punctuation that introduces the quote
  ('texted REYES: "..."', 'wrote, "..."') never ends it; a comma, semicolon, colon or
  period ends it only when the words from it to the quote are the plain main-clause shape
  and no main clause stands before the opener (the sentence's words before it, past a "how
  long" phrase such as "the day" or "two hours", are none or only the range's words, a date
  and lead words), so 'At 9:10 p.m., after REYES called him, PETROV wrote "ok"' ends it,
  while an appositive ('after PETROV, his brother, texted') and a mark inside a trailing
  clause ('went offline since, earlier, PETROV wrote', 'after the following: PETROV
  wrote') do not; a period also needs a verb before it and never follows a short capitalized
  word or dotted letters, so "Mr.", "St." and "U.S." never end it ('after the retired Mr.
  PETROV texted', validation overseer run 11 on f203764); a "!" or "?" never ends it, nor
  does any mark that ends a sentence (". " before a capital, "!", "?", ";") or any mark after
  a clock time of the range inside the clause, which is that clause's act's time (Claude duet
  on 921f953 and d0fc27f); "and" and "but" never do. A quoted row also keeps a clock time only
  when the time stands in the quote's own sentence (from the last sentence end or ";" before
  the quote to the next one after it), so another sentence's time is never the quote's ('At
  4:00 p.m., after REYES left the group! PETROV texted "..."'); a title's period ("Mr.
  PETROV") counts as a sentence end there, failing closed. In that sentence the time also
  stays off the quote when it already has an act: words with a verb of a timed act (any -ed
  form or a common irregular one: "went offline", "arrived", "left", "was arrested") stand
  between the time and a joint (comma, semicolon, colon, bracket, dash, full stop, "and",
  "but") before the quote ('At 4:00 p.m. the SECOND PHONE went offline, PETROV having texted
  REYES "..."', '... (PETROV texted', '...offline.PETROV texted'; validation overseer family
  GS). Lead words, dates, zones and weekdays are not such words, nor is a clause an opener
  begins, words with a send or say word, or a participle before an "as" that names a quote
  ('the account displayed as "Ay Bee," user ID 12, wrote'), which names an account, not an
  act. Lost time, not a wrong answer: 'REYES reached her house and wrote "..."' (kept since
  the fifteenth Claude review on #285) is now refused. An opener that begins its sentence
  with no verb before its first comma, with the range's clock time after that comma, is a
  phrase ('After the call, at 9:10 p.m., PETROV wrote "ok"'). A quote inside the clause keeps
  no time when a comma closes the clause past
  the quote, or when any word beyond the range's own words, clock times, dates and closing
  punctuation follows the quote to the sentence's end ('after PETROV texted REYES "..." he
  went offline'). Otherwise it keeps the time only when (a) a clock time of the range stands
  after the quote in its clause ('Two days after the RAID PETROV wrote "ok" at 9:10 p.m.') or
  (b) the words before the opener are only the range's own words or its clock time, one plain
  date and lead words ('At 9:10 p.m. after Mass PETROV wrote "ok"'). A main clause before the
  opener ('the SECOND PHONE went offline two hours after PETROV texted REYES "..."', 'the
  call ended, about two hours after ...') leaves the quote the clause's act. Each earlier fix
  covered one position or one punctuation mark (comma-closed, then a main clause after the
  quote, then the trailing clause, then a closed subject list, then punctuation in the gap);
  the tests now build the forms from parts (opener x clause body x what stands right before
  the quote x quote marks x the clause's place in the sentence, 30,240 cases, and a main
  clause x opener x a mark with a plain clause inside the gap x what stands before the quote,
  13,860 cases, "!" and "?" included; every one refused) so a new form is held by default. A
  real sentence end after
  a short capitalized word ("met Ann. PETROV wrote") is not read either (a lost time, safe
  side). All of these were on main
  too: a true claim of each form was CONTRADICTED on case01 (Claude duet on adb47f3,
  670177c, b59223d and 9f5f159, overseer run 11 on f203764; end-to-end tests). In any claim of two acts, a quoted row keeps the time only when the words from
  the sentence's start to the quote are that same plain main-clause shape, once the range's
  own words, one plain date and lead words are taken out (`_plain_before_quote`): 'having
  received "sure", PETROV called him', 'because REYES had written "sure"', 'REYES having
  written "sure"' and 'after REYES wrote "sure". PETROV called him' keep no time. All of these
  were on main too (validation overseer probe run 5 on ac8595b). In a claim of one act, a
  quoted row keeps a clock time only when a send or say word governs the quote, in one of two
  shapes, which are the whole rule: a word from a closed list (wrote, sent, texted, told,
  asked, replied, reacted, asking, stating and their other tense forms; "read" or "reading"
  only right after a message noun or its "to/from X", since after a person or "was" it is a
  read receipt) in the quote's own clause before it ("SUBJECT-1 wrote to SUBJECT-2 on WhatsApp, "..."", "a text
  message reading, "...""; a comma-set phrase that "despite", "with", "after" or another
  subordinating word opens is a clause of its own, an appositive is not); or the quote
  directly followed by "was" or "were" and "sent", "received" or "written" ("SUBJECT-1's
  WhatsApp message "..." was sent at"). "after his "sure"" with no send or say word, "did not write", "deleted the text", "drafted", "would send", "resent",
  "unsent", an upload's caption and "PETROV read "..."" keep no time (overseer probe runs 6
  and 7 on 6f81660 and 0b88c3d). Only a plain main clause keeps the
  time: between the set-off clause's comma and the quote, a subject (a name the case's records
  give, as the claim writes it, with or without "the": a person the expert created or their
  alias, or a phone's name, `_names_written`; a pronoun; or "the" and a role word such as
  "phone" or "user"), one plain send or receive verb ("wrote", "sent", "texted", "received",
  "replied" and the like; not "forwarded" or "drafted"), and an optional recipient (the same
  slots) and message noun ("the text", "a WhatsApp message"); after the quote's closing mark,
  closing punctuation alone (`_plain_main_clause_re`, `_QUOTE_TAIL_RE`). A word in capitals the
  records do not give is no name, so "MONDAY PETROV wrote" and "PETROV ALREADY wrote" fail the
  shape whatever list they are on. Any day, month, time or negation word anywhere in the main
  clause, names included, also refuses it, and so does a digit outside a name
  (`_MAIN_TIME_WORD_RE`), since it may put the quote's act at another time. This replaces a list
  of day words (Claude duet on e85a1b5 and 576ccc8; Grok note on PR 100; overseer probes on
  27fd5f0, 1e841b3 and fa6cada). The rest of the sentence has one form too: before the set-off
  clause, only the range's own words and one plain date at most ("On July 22, 2024,"), with "on", "at",
  "about", "around", "approximately" or "roughly" and commas (`_plain_lead`: "Before 9:10
  p.m.", "An hour after 9:10 p.m." and "At 9:10 p.m. REYES logged off and" refuse); and the
  set-off clause after its "after" or "before" passes the same word and digit refusal ("after
  REYES called him the next morning" refuses). Overseer probe run 3: 102 of 108 refuse, 8 of 8
  plain controls keep the time. The 6 left ("did not write", "deleted the text", "drafted the
  text", "would send", "resent", "unsent") hold no second act code finds, so they keep the
  time on main too; the verb word stays a word no check reads, so the claim keeps an event and
  never passes on the checks alone (tested). The colon of "9:05" and the dots of "a.m."/"p.m." no longer end a quote's clause (`_CLAUSE_END_RE`), so D063's quoted message
  keeps its own time. A dot counts as part of "a.m." only where an "m" follows the letter, so
  "Phone A." and "Exhibit A." still end the clause. The period after "a.m."/"p.m." ends the
  clause unless the same time phrase goes on right after it: a date or weekday ("on March 3"),
  a zone ("EDT", "(ET)", "Eastern"), or, in lower case only, "on", "in the evening", "that
  night" or "local" (a sentence that opens "On" or "That night" ends the clause). Any other
  word, a dash, a bracket, a bare time or a line break after it starts the next clause
  (Claude duet on 4f5c8a9: seven wordings that kept the other act's time now refuse it). A
  second clock time after the quote ends the clause too, unless the two are one range (joined
  by a dash, "to", "until" or "through", or by "and" after "between"; `_one_range`): 'wrote
  "ok" at 9:00 p.m. on March 3 at 11:40 p.m. REYES called him' keeps 11:40 for the call
  (Claude duet on 2db35a0: seven such wordings now refuse it; three range wordings still
  keep their time). A time a determiner or possessive opens ends the clause too ("to the
  9:10 p.m. message PETROV sent", `_TIME_AS_MODIFIER_RE`).
  Also from the fidelity validation: a refusal reason that quotes a word code read in lower case
  now shows it as the claim writes it outside quoted words (`_as_written`), not re-cased
  ("'november'" for "November", Android 13 D106). It covers the words before a count's clause,
  a count's extra word, a limit on "exchanged", the words a claim states beyond its checks, an
  app alias, a plain-word app and the wider-app and ambiguous-alias refusals. Reasons only; no
  assumption changes.
- Where: main (#303, merged 2026-12-21)
- Verified: new tests in tests/test_fill_quotes.py (both claims; three more act-clause wordings
  refused; three one-act wordings kept; the wordings from two Claude review rounds on #303);
  re-cased reasons in tests/test_fill_calls.py and tests/test_assumption_filler.py (each fails
  before the fix); targeted filler tests pass. Free replay of stored
  filler answers (no model call, cloud container, 2026-12-15) against #287's head: only v5 V025
  changes, code_checked to untested. Its event row is now refused (it borrowed the time), so
  SUBJECT-2 is tied to nothing and the claim is dropped. Verdict stays unproven, as gold says.
  0 false supported or contradicted on all three phones. `make eval` identical to main. Replay
  gains and losses on v5 are regression evidence only; v6 is the first honest measure.
  Claude duet on 4f5c8a9 (after the merge of main, filler 21): eight refused wordings in
  test_fill_quotes.py (seven fail before the fix); free replay of 663 stored claims (a13, iOS 15,
  v5, X6) against the merge: no change, 0 false; `make eval` the same.
  Claude duet on 576ccc8: the twelve wordings it named and "went offline and, after REYES
  called him, wrote" are refused (tests in test_fill_quotes.py, all failing before). Grok's
  round 3 note is closed in the same pass: a clock time before the quote now pairs with one
  after it in the quote's clause, so 'at 9:00 p.m. PETROV wrote "ok" at 11:40 p.m. REYES
  called him' keeps no time (a dot after "p.m." before a name is read as the same clause,
  safe side). Free replay (663 claims) against 576ccc8, 27fd5f0, 1e841b3, fa6cada, adb47f3, ac8595b, 6f81660, 0b88c3d, 670177c, b59223d, 9f5f159, f203764, 921f953 and d0fc27f: no change, 0 false; `make
  eval` the same.
- Open: in a claim of one act, a quote governed by another act than sending (telling about,
  opening, deleting, screenshotting) can still take the claim's clock time when a send or say
  word stands before it ('PETROV told REYES about the text "..."', 'PETROV opened the chat
  where REYES wrote "..."', 'PETROV sent a screenshot of the text "..."', 'PETROV reacted
  to the text "..."', and 'REYES re-sent "..."', where the hyphen splits "sent"), and so can
  a quote another word governs beside a send word ('PETROV texted REYES despite "sure"',
  '... about "sure"', '... following his "sure"'). On main too; 0 of 663 replay claims. Post-v6 item. In the 'told REYES about the text
  "..."' form no row holds the other act, so when the quoted message's own sender and time
  happen to match the claim's time the claim comes out checked SUPPORTED, resting on the send
  and not on the act the claim states (reproduced on synthetic case01, 2026-12-21, review of #360). The second
  one-act shape ("... "..." was sent at") was read off the replay's own
  claims (a13 D125, ios15 B38), which the first shape alone lost. Two replay claims change
  tier only, no verdict: a13 D147 ('The GroupMe conversation that "X" opened with "..."',
  no send word) and v5 V006 ('that read, in part, "..."', where "in part" is read as its own
  comma-set phrase). The leading time is kept beside a set-off act clause only for V025's shape (subject,
  act verb, recipient, message noun, quote); any other main clause, however plain, is
  refused (a lost time, safe side). A name written in lower case, a name the records do not
  give, or a handle in a name slot is refused the same way. The subject and verb lists are fail-open for other wordings (a lowercase subject of
  two or more words, an irregular verb not on the list); an "until", "since" or "while" clause
  is read only for a quote inside it, never as a second act for a row with no quote; a clause
  opener off the list ("at the point that", "the second") is not read, so its quote keeps
  the time; an after-clause whose verb is on no act list, with no comma before the main
  clause and after the clock time ('At 9:10 p.m. after REYES left PETROV wrote "ok"'), is read
  as one act, so the quote keeps 9:10 (post-v6). The forms the Claude duet notes on 921f953
  and d0fc27f named (the mirror form, a new sentence, ", and later") are closed by the
  own-sentence, clause-time and timed-act rules above.
  Named limit, merged with it by Shayan's decision (2026-12-21, "Merge now, fix the rest after v6"): another act's clock time can still
  become a quote's in these forms, each also wrong on main, so this PR leaves fewer of them
  than main and adds none. (1) The time after the other act's verb ('The SECOND PHONE went
  offline at 4:00 p.m., PETROV having texted REYES "..."'); (2) a timed-act verb off the list
  or a form of "be" before a joint ('fell silent', 'was shot, and', 'The raid was at 4:00
  p.m., and PETROV texted', 'is offline, and'; validation overseer GT3, GT4, GT10); (3) a
  who or which clause ('PETROV, who had left the group at 4:00 p.m., texted'); (4) the time
  after the quote as a participle or noun phrase ('"...", the SECOND PHONE going offline at
  4:00 p.m.', '... ahead of the arrest at 4:00 p.m.'); (5) "p.m." before a new sentence, which
  hides the sentence end ('REYES left the group at 4:00 p.m. PETROV texted'); (6) family R
  above; (7) the no-comma after-clause form above. Four of (1) to (4) come out CONTRADICTED
  end to end on case01, on main too. The whole-class allow-list the Claude duet proposed on
  864c12c (keep a time only for a plain main clause with nothing past the time, or V025's
  shape) closes them but turns 20 of 279 decided replay claims, all right, to unproven and
  changes 76 tests; it is the post-v6 starting point (a local branch, with a variant for (2)).
  Not this PR's code, recorded here for the post-v6
  list (validation overseer, 12-20): the count check's `_calls` does not read
  `numbered_copies`, so a call flagged may_be_read_twice is set aside only by the 60 s twin
  rule; copies that differ in time could make a count fail on excess (never a false
  SUPPORTED).
- Affects: performance (fidelity: fewer borrowed clock times; one v5 claim loses coverage)
- Status doc: applied 2026-12-21
