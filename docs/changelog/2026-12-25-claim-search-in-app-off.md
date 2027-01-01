## 2026-12-25: Claim search in the app, off (#377)
- Changed: a step that searches the records for each claim the rules leave Unproven and proposes,
  part by part, what they show (`core/audit/claim_search.py` 0.7.0, on
  `core/audit/record_search.py` 0.11.0 and `core/audit/claim_answer.py` 0.15.1). It runs after the
  audit, on the case's model, in rounds: the model asks for up to 8 searches, code runs them and
  prints what they find, and the model answers with the claim's own words in parts, each called
  shown, differs, confirm or open, with record ids, exact quotes and searches. At most 8 rounds;
  one more try after a refused or unusable reply; then no answer.
  - Code checks every answer and only refuses. Every claim word is in a part, each quote is in its
    record, and each search finds the same number of records again. In a part called shown or
    confirm, a clock time, day, phone number, call length and quoted word must fit the records it
    rests on. A part stays open when it says what somebody meant or whose an account is, that
    people spoke when only calls are cited, that there was none without a period the claim names
    end to end, or who wrote while a message says somebody else was using the phone or account.
    A count called shown must be one its searches or records make up, and a record that went the
    other way does not show who called or wrote.
    A part called shown is refused when the cited record names another app, direction, sender,
    weekday or kind of call than the claim; a part called differs, when another record between the
    same two sides fits the claimed day and minute.
    Words the model quotes in its reason must be in the claim, a cited record or something it read.
  - What a part may rest on (after a blind run found 2 wrong "all shown" answers in 237): who was on
    a side comes only from a record that stores that account there (`claim_who.py`), and the parts of
    one event from one record; a first, last, only, all or never only from a search of the period the
    claim names, over full extractions, that code runs again itself (`claim_reach.py`); a count from
    the different records that fit what is counted (`claim_counts.py`); and of a call only what a log
    holds (`claim_calls.py`, `claim_phones.py`, `claim_times.py`). What these cannot read is open.
  - A check refuses only what it has read with certainty. In blind run 2 a phrase that a check
    could not place was open, and that turned away 35 right answers, so such a phrase is let
    through now, except in two checks: who was on a side, and the reach of "first", "only" or
    "never". More wrong answers get past the code alone for it (see Verified).
  - What is told of one call or message rests on one record: a part is refused when every record it
    cites is plainly another one than the rest of that sentence tells of (`claim_one.py`). A role
    no record holds ("the supplier", "her brother") is open (`claim_roles.py`).
  - Words a claim reports without quoting them are laid beside the cited messages of the one who
    wrote them. A denial, another code, figure, unit, day or app, or an act of somebody else in the
    message makes the part open (`claim_said.py`, `claim_against.py`, `claim_content.py`). A
    person's name no expert tied to the account needs confirming, even when a contact is saved
    under it (`claim_saved.py`).
  - Code compares the counts, periods, figures, codes and names it reads in a part with the records
    the part rests on, and leaves open many wordings it does not read. It does not read every
    wording, so a wrong part can still pass (see Still open). A count takes its days from
    the claim's own sentence alone, and an answer that calls every part shown has to hold together:
    a sentence of one message or call rests on one record (`claim_together.py`).
  - A search over a period says how many records of that kind have no usable time: none stored, or a
    date outside 1990 to the day of the import plus two days (`core/usable_time.py`, #407), such as
    1970. Such a record is in no period, and the date its file holds is still printed. A count, "only",
    "longest", "first" or "last" over a period is open while such a record of the same phone and
    kind, in an app the claim does not exclude, could belong to it. A sentence that states no day,
    time, number, quote or act of somebody on a side of the cited records cannot be called shown
    together with the sentence beside it: it is a part of its own (`claim_sentences.py`). Both came
    from blind run 3 and no unseen claim has tested them.
  - Words of a part that code refused cannot come back on the other side in the second answer:
    "differs" never as "shown", nor "shown" as "differs", however the claim is cut. They are open.
  - A part that says "did not", "none", "only", "first", "always" or the like cannot be called shown
    beside a message or call alone. It is open unless a search code runs again carries it, or the
    cited message itself denies or says the same (`claim_denials.py`).
  - A quote is read as one in any marks: "...", '...', «...» or „...“ (`claim_marks.py`). A quote that
    cuts a number of the message short is not what the message says ("meet me at 5" of "meet me at
    5:30", "$1" of "$1.5k"), nor is one with another currency sign: such a part cannot be called
    shown, and "differs" is accepted. What one number is comes from the exhibit matcher (#401). A
    number that the claim gives in its own words is held to the same: "told NOOR to meet at 5" is not
    shown by "5:30", nor "2 lamps" by "2.5 lamps"; "about 5" is by "5:03" (`claim_content.py`). These
    faults were found after blind run 3, by the bug hunt of 2026-12-30; no unseen claim has tested the
    fixes. A number in words cut short ("meet at five" of "five thirty") still passes.
  - An outgoing text whose recipient the file left blank takes the recipient from its chat id, only
    for one-to-one chats, and the card says so. Such a record never shows that it was received.
  - Claims and records stand in the prompt between lines with a random marker that no text in them
    can hold. Tests plant instructions in a message, a contact's name, an attachment's name, a chat's
    title, a source file's name and a claim.
  - It writes no evidence item, assumption or verdict. Each round is logged (`claim_search.round`),
    then the answer (`claim_search.answer`). `mabillon verify-bundle` runs the searches and checks
    again on the stored replies with no model. A bundle without the phone's other records leaves
    these entries out, and the step's prompts.
  - The claim page has a card, "What the records show for this claim", with Accept and Reject for each
    part (`claim_search.accept`, `claim_search.reject`). A decision is tied to a hash of the part and
    its records, and does not change the verdict. The report prints nothing new.
  - The Audit progress page counts the claims searched, and Stop ends the search after the claim in
    hand. The audit is complete by then: a stop, a cloud pause or an error in this step leaves every
    verdict, and the line on the page says so.
  - On an untested claim's page, "No record settles this claim" (the other change in this
    PR) gives way to a link to the card once the search looked for it.
    Citation tracer 0.21.2 reads that line in its new wording.
  - Off: `Components.claim_search` is None, and nothing in the app or `mabillon audit` sets it. Its
    prompt is signed (`core/audit/prompts/claim_search.md` v1.0, 2026-12-29, the draft in
    `docs/prompts/claim_search_v1.md` word for word), and `docs/SECURITY_PRIVACY.md` has the signed
    text on what the step sends.
- Where: PR #377
- Verified: `tests/test_claim_search.py` (synthetic case01) and `tests/test_claim_search_checks.py`
  (a small made-up case; each check with an answer it refuses and one it lets through),
  `tests/test_claim_search_wrong_details.py`, `tests/test_claim_search_wordings.py` and
  `tests/test_claim_search_hostile.py` (broken replies and records), scripted
  models only. With the step off, a case01 audit's whole database as SQL, report and three bundles
  (whole case, default, records and prompts) were byte for byte those of main `55df6292` (fixed
  clock and build label; Linux cloud container, 2026-12-25). The claim and progress pages were
  looked at in Chromium at desktop and phone width with scripted answers.
  Practice runs outside the app, 2026-12-25, Opus 5.5 in Claude Code sessions, are development data
  the search was tuned on and no claim to customers. On 587 claims, 0 wrong shown and 1 wrong
  differs (disclosed); right on 84% of 265 answerable claims on real phones and 76% of 122 synthetic
  ones. On two sets of 120 new claims written by agents: 0 wrong; right on 81 and on 76 of 90
  answerable ones. A second agent confirmed the second set's keys; no person did.
  Blind run 1, 2026-12-25 (400 synthetic claims on public test phones and made-up cases, written and
  keyed by agents apart from the builders, Opus 5.5 in Claude Code sessions, checker 0.6.1): MISSED
  its bar of no wrong answer. 2 of 237 answers called all shown were wrong, 0 of 247 answers
  with a part called differs; 268 of 316 answerable claims right. That set is development data now. The new
  checks refuse both wrong answers.
  Blind run 2, 2026-12-25 (400 new synthetic claims, 100 of them read twice, checker 0.8.0 as frozen
  at `fc4473fa`): no wrong answer (0 of 240 called all shown, 0 of 239 with a part called differs),
  but 224 of 321 answerable claims right, 69.8%, under its bar of 75%, and 27 of 46 on one phone
  held out, under its bar of 60%: MISSED on coverage. That set is development data now.
  After it the checks were rewritten on 2026-12-26 in a cloud container, by replay of stored answers
  (no model run). Of 2,766 right answers to practice claims 103 are refused; no check but the two
  named above is alone in refusing more than 4 of them. Of the 300 made-up wrong answers below 20
  pass, 4 before.
  Wording check, 2026-12-26 (204 new claims by six agents in styles not used before, Opus 5.5 in
  Claude Code sessions): 138 of 162 answerable claims right, 14 of 191 right first answers refused
  (7.3%, over the limit of 3%), 1 counted wrong, where the key may be. Used for fixing since.
  Second wording check, 2026-12-26 (204 more new claims, this checker): 137 of 162 answerable claims
  right, 17 of 191 right first answers refused (8.9%), none wrong. It missed the 3% limit too. That
  limit was then replaced by 0 wrong and at least 80% right by the project's reviewing session, not
  by Arsh; the bars of the blind run did not move.
  Telling the model what the code doubts instead of refusing was tried on 160 stored answers on
  2026-12-26 and left out: no wrong answer stood, but at least 2 of 55 right ones were lost.
  Blind run 3, 2026-12-26 (400 new synthetic claims, 100 of them read twice, checker 0.9.0 as frozen
  at `6b420daf`): no whole answer wrong (0 of 240 called all shown, 0 of 240 with a part called
  differs) and 252 of 320 answerable claims right, but 6 of 1,238 single parts were wrongly called
  shown, where the bar is 0: MISSED. Three were a count of calls that left out two calls with no
  stored time, three a sentence of argument called shown with the fact after it. All three blind
  runs missed a bar.
  The two rules made for that (checker 0.10.0) were replayed on the stored answers of all 2,027
  claims on 2026-12-26 in a cloud container, no model run: the six parts are refused and none is
  wrong but the disclosed one. 26 right final answers to answerable claims are refused, 9 for a count
  and 17 for a sentence of argument. With that sentence made an open part by hand, the 17 pass: 10 are still
  right and 7 supported claims are open, so 245 of 320 in run 3. The rule reads only parts of two
  sentences or more: a sentence of argument that stands alone and is called shown gets past it, and
  so does one with a date, a number or somebody's act in it.
  Recheck of those two rules, 2026-12-26 (100 of the same claims, 30 of them those the rules touched,
  fresh Opus 5.5 readers in Claude Code sessions, checker 0.10.0; development data): 1 whole answer
  wrong. The claim says a call lasted "about four minutes" and the log says 186 seconds. The reader
  first called that part differs; code refused it, since "about" allows a quarter, and the reader
  then called it shown. 1 of 361 parts was wrong, the same one. All 24 answers that the two rules
  refused passed on the second try. With those readings, 245 of 320 claims of blind run 3 are right.
  The rule on refused parts was made for that answer. Replayed on all stored answers with their
  repeats and the recheck: 0 wrong but the disclosed one, and no right answer lost.
  Fresh misleading denials, 2026-12-26 (seven sets of 50 false and 50 true made-up answers, by agents
  who had not seen the code; no model run): before `claim_denials.py`, 180 of 300 false ones of the
  first six sets passed; on each set's first run with it, 34. It was changed after each of those
  sets, so they pass 0 now and that proves nothing. Of the seventh set's 50, not seen before, 24
  passed the old check and 2 pass this one. It refuses more true ones: 109 of 300 against 56, and 23
  of 50 against 10. Replayed on all stored answers: 0 wrong but the disclosed one, and 15 right ones
  lost, so 238 of 320 answerable claims of blind run 3 (74.4%), just under the 75% bar.
  Quote marks and cut numbers, 2026-12-30 (`tests/test_claim_marks.py`, checker 0.12.0), in a cloud
  container, no model run: replayed on the 1,500 stored answers of the three blind runs, 1 ends
  another way: a right answer (key: supported) that had been refused, because the words between two
  quotes in straight marks were read as a quote, now passes. No right answer is lost. The 880 claims
  that quote something, replayed with their quotes in single, curly single and angle marks, all end
  as written. A quote cut inside a number was tried 24 times on those answers: 22 stood before; 8
  stand now, each because that part is called differs, as it should be.
  Code review, 2026-12-30: four faults fixed, with tests. A name the examiner gave a number ("the
  BURNER") was read nowhere in the search. "A hundred", "a dozen" and "a grand" in a message stood
  for one another, and in a claim were not checked. "40-50" bore out $4,050. None of the 1,500
  stored answers changes, so they do not test these fixes.
  Second review, 2026-12-30: two faults fixed, with tests. A figure is now one thing, its number,
  scale, unit or currency and whole written form (`core/audit/claim_figures.py`): "3 days" told as
  30 days, 300 euros as $300, "$1.2 million" as "$1.2 billion", room 214 as room 241 or "the 3rd" as
  "the 23rd" is refused, and "$1,200" and "1200 dollars", "2 weeks" and "14 days", "half a pound"
  and "8 oz" are the same. Tested as 21 kinds of figure by every such mistake, both ways round, in
  four wordings. A filter name that the model made up is printed as its own words, never as markup.
  A name read as another ("Marco" told as "Mario") is still the examiner's to see: the page prints
  the message beside the part. None of the 2,327 stored searches changes.
  Third review, 2026-12-30: three faults fixed, with tests (`tests/test_claim_search_narrowed.py`).
  A count is now of every record the claim's own words fit: "There were 10 calls on Item 1" rested
  on a search of the incoming ones, of 18. A search kept to a way, phone, person, app, length, word
  or days that the claim does not name is widened over them. A date elsewhere in the paragraph
  bounds no count (since the fifth review also not for "that period"), so a right count "that
  spring" is open.
  "1500 messages" with no comma was not read as a count, and is. A bundle with the prompts and not
  the records no longer holds the claim search's prompts, which print messages. Of 384 made-up
  counts on a narrower search in 30 wordings none passed; the next review found others that did.
  None of the 2,327 stored searches changes.
  Fourth review, 2026-12-30: more wrong figures and names in plain wording, closed by default. A
  figure is refused when the message gives its number to something else: another currency (yen,
  pesos, Canadian dollars), another thing ("20 pills" of "20 grams"), another unit of one ("a kilo"
  of "a pound"), a place with a letter ("apt 6B" of "apt 5B"), a plate, "3 of them", or a pickup on
  another day than the message names. A name is held in full, by its initials or as an alias an
  expert entered: "Mario" no longer passes on "Marco". Slang stays open: "5 keys" is not "5 kilos".
  35 kinds of figure are tested both ways round. None of the 2,327 stored searches changes.
  Fifth review, 2026-12-30: counts, periods, figures and names in new wordings still passed, so the
  default is turned round: a wording code finds and cannot read is open. Refused now, each with a test and its
  right twin: "165 messages, Telegram included" on a Telegram search, "8 calls before the arrest" on
  a search of two weeks, "300 dollars" for "300 naira", the 4th floor for the 3rd, a VIN with one
  other character, "Marcos" for "Marco", and "naming Mario" beside a message that names nobody. A
  message in other letters bears out no name or day. Crossed tests cover figures, names, count
  scopes and date ranges. On 1,608 made-up wrong counts none passes, 280 did before; that is
  true of this set only.
  Two sets of 200 new claims in plain police wording, half of them wrong, 2026-12-30: one Opus 5.6
  reader per set, who had seen neither code nor tests, on ten practice phones. Agents (Opus 5.6 in
  Claude Code sessions) stood in for the app's model, no API. Through the whole step 0 of 200 wrong
  claims came out as shown and 137 were called differing; of the right ones 63 and 67 of 100 came
  out as shown, none as differing. The readers' keys did not say which claims the files can answer,
  so this is no measure of the 75% bar, and both figures are under 75. With the key in hand and told
  to get the wrong ones through, agents got 34 of 100 past the code alone in the first set and 22 in
  the second. So the code alone does not stop every wrong answer.
  Three things changed after those runs: a rule on the claim's days came out, because it only cost
  right answers; the rule on one event no longer refuses two days or times, a time told by another
  record ("a minute before the call"), a part that runs over two sentences, or a yes with the
  question right before it, which older right examples in the tests need; and digits joined by
  hyphens ("439-895") are compared whole.
  Sixth review, 2026-12-31: figures, counts and periods in new wordings passed again, and a false
  claim cut over two sentences did. Refused now, each with a test and its right twin: "$300" for
  "R300", "300 shilling" for "300 dollars", "ticket number 44812" for 44821, "X-300" for "X-200",
  "the fourth stall" for the third; "10 calls (PETROV's included)", "4 calls lasting any length of
  time" and "13 messages across all apps" on narrower searches; and "gave the code 204417" on a text
  of another day than the claim's. The rule on the claim's days is back for that. A number that
  names something ("ticket number", "extension", "#") is now compared like any other. A count over
  "early March" is shown only when it is the same whether that ends on the 7th, the 10th or the
  15th. The recorded answers of both sets replayed on this code: still 0 of 200 wrong ones shown, 60
  and 68 right ones, 5 and 21 for the agents with the key.
  Stored answers, no model run: of the 2,327, 19 end otherwise and 13 of 1,411 right ones are lost
  (E0163, E0298, E0156, E0234, C0003, C0191, C0463, C0100, case4-C28, case5-C28, case5-C30,
  case6-C28, case6-C30), so 1,398 of 1,768 answerable claims are right, 79.1%, where it was 79.8%.
  On blind run 3 alone it is 228 of 320, 71.3%, as before, under its bar of 75%.
  880 stored claims with their quotes put in other quote marks: the same outcome, all of them.
  Seventh review, 2026-12-31: four kinds passed again. Refused now, each with a test and its right
  twin: a letter or two set off from a number ("R 300" for "$300", "Kz 300", "L 300"), any code of
  letters and digits ("XJ-9" for "XJ-8", "seat 2A" for "seat 3A", "SUBJECT-2") and a leading nought
  ("0042" for "42"); a count over days no list places ("at the close of March", "the opening days",
  "the days around March 10", "late February and early March"), and a month told on a search alone
  whose finds are not of it ("There was a call on Item 1 in April 2026"); a part that gives one
  day's text what another day's said, whatever else the sentence says of time or likeness ("the same
  code as on March 2"); and names that are also words ("Mark", "Will", "Summer", "June would pay").
  About 300 more wordings of these kinds were then tried and what passed was closed, but for those
  under "Still open". A fresh reader (Opus 5.6, no model run) then broke that code before it was
  pushed, so the rule was turned round: a number of any kind in what somebody is said to have
  written stands in the message (`core/audit/claim_told.py`: years, "9 o'clock", "every three
  weeks", 60/40, addresses, ordinals, limits, ages); one day is counted alone only after words such
  as "on" ("up to March 15", "from March 15 onward" and "excluding weekends" leave the count open,
  and "March 15 and 29" are two days); a name that is also a plain word stands in the message as a
  name (`claim_names.py`: "he will pay" names no Will, "mrs green" no Mr. Green); "the same code"
  is held by both messages; and a text dated by its month alone is one text. Tested with 307 wrong
  numbers on 100 messages and 35 ways to name a period (`tests/test_claim_told.py`,
  `test_claim_search_narrowed.py`, `test_claim_together.py`). Checker 0.13.2. Replayed: none of the 2,327 ends another way than after the
  sixth review; both sets of 200 as there (0 wrong ones, 60 and 68 right, 5 and 21 with the key).
  Eighth review, 2026-12-31: five kinds passed. Its examples are refused now, each with a test and its right twin
  (`tests/test_claim_ordinary.py`): a number taken out of the words that say what it is ("needed 7"
  on "need 10 have 7", "5 grams" on "5-10 grams", "four or five" on "bring 4"); a named time that no
  check read ("the second half of March", "Christmas Day 2025", "over the weekend", "10:00 CET"),
  now compared with the record or open (`core/audit/claim_ordinary.py`); one text that rests on two
  records ("At 10:00 a.m. ADEYEMI texted QUILL asking for $300", the $300 in a text of 6 p.m.); a
  month or feast where a name stands ("June texted QUILL"), "Max" on "max it", and "Diaz Jr." where
  no name on a side has it; and a count of all that somebody did whose own phone is not in the case
  ("ADEYEMI made two calls": this phone shows only those with its user). Checker 0.13.3. Replayed:
  none of the 2,327 ends another way; both sets of 200 as before (0 wrong, 60 and 68 right).
  Ninth review, 2026-12-31: other wordings of the same five kinds pass. Two were slips in the code
  and are fixed: most wrong first names that open a sentence or follow "from" ("Mario Diaz texted
  QUILL", from Marco Diaz; not one that is also a plain word or a title, such as "Will Diaz") and
  "ADEYEMI made two phone calls". The others are not closed one by one: they are named under "Still
  open". Checker 0.13.4; the replays end as above.
  Tenth review, 2026-12-31: three lines of this note said less passes than does. They are corrected
  here and under "Still open", and the code is unchanged. Shayan chose on 2026-12-31 to merge the
  step, switched off, with these known limits.
  Joined main on 2026-12-31 (with #408 and #423). A record with an unusable date now stands with
  those that have none, so the last, first or longest record of a period is open beside one. Both
  sets of 200 as before (0 wrong, 60 and 68 right, 5 and 21 with the key). Of the 2,327 stored
  answers one ends another way: "last outgoing iMessage", right, is open now, because a GroupMe
  message on that phone has no usable date and code does not read "iMessage" as shutting GroupMe
  out. The join showed a gap that was there before it for a record with no stored time: no day or
  hour of the claim was compared with it, so "on March 4" passed as shown, or as another day. A
  part that says when is open now beside such a record (`core/audit/claim_ordinary.py`), with
  tests (`tests/test_claim_search_undated.py`). Checker 0.13.5; no stored answer changed by it. Refusals say "no usable time". Two lines under "Still open" that no longer pass are gone.
  The Claude duet's review of 2027-01-01 found two gaps, worked on in checker 0.14.1. The line just
  above was not true of times in capitals ("At 10 PM", "On SUNDAY"), nor of hours and days in words:
  many words for a time kept such a part open from then on, but not "thu", "3ish" or "in the P.M.",
  and not one that ends the sentence after what the message asks ("asking for 300 on Thu"; see
  0.15.1). On a record that has a time, an hour or a day in words, a short weekday and a feast in
  capitals are compared with it where code reads them as the claim's own time. And a
  part that says whose a number, an account or a phone is ("the number was Toby's", "Toby is the
  user of ghost88") passed in most wordings; one Accept then made such a claim Supported.
  `core/audit/claim_whose.py` (new) keeps it open from the other side: a part that speaks of one and
  of a person passes only where they meet in something sent, received, called or said, or where an
  expert tied that account to that person; the name a number is saved under is shown only by the
  contact entry that holds both. And a claim that calls a party of a message or a call by what
  somebody is ("The defendant texted QUILL", "a man", "the shooter") passed in full beside a number
  tied to nobody. `core/audit/claim_party.py` (new) keeps any such word open: a party is a name, a
  number, one of the case's own words for somebody, or a word that says nothing ("the user", "the
  caller", "a person"). It settles when an expert records "the defendant" as another name of the
  person they tied to that account. Whoever wrote the claim ("your affiant", "I") is no party either.
  No part may begin or end inside a name or a number ("Vera" and "Quill texted"). Tests: `tests/test_claim_whose.py`, `tests/test_claim_party.py`.
  Both sets of 200: 0 wrong, 59 and 67 right (59 and 68 before); with the key 4 and 21. Run 3: 227
  of 320 (228 before). Of the 1,398 right stored answers, 11 no longer pass.
  The duet's next review, 2027-01-01, broke both again: an unknown name that opens a sentence ("Toby
  is the user of ghost88", which this note had called closed), the recipient named as who asked
  ("The text asking for 300 was sent by QUILL" on a text she received), a party in rare wordings,
  and "thu", "3ish" and "in the P.M.". Each of these reached a verdict after one Accept. Checker
  0.15.0 judges the words instead of the sentence around them (`core/audit/claim_words.py`, new),
  after every other check and never in place of one:
  a word for a person (WordNet's 7,816) keeps the part open unless it says nothing ("the user"),
  stands in the cited text (that let a name through; see 0.15.1), or is what the case calls somebody
  tied to that record; who speaks of
  the records ("the affiant", "an examiner") may do so and may not be a side of one; a capitalised
  word, also one that opens a sentence, or one in no English word list (SCOWL's 79,608) is a name,
  and is open unless it is a plain word, in the cited text, in the case's apps and phones, or on a
  side of that record; a name or number on a side passes only where the words beside it give it the
  side that the record has it on; a name and a number in one part pass only where an expert tied
  the two, a contact entry it cites holds both, or the record has them on opposite sides; and beside
  a record with no usable time the words for a time that it knows, and any figure no other check
  read, are open where they are the claim's own.
  The word lists are five local files in `core/audit/words/`, read when the check first runs; nothing
  is fetched. They come from WordNet 3.1 (Princeton University's WordNet license: words for a person,
  a time, and for telling), SCOWL sizes 10 to 60 (its own free license: English words) and the Moby
  first names (public domain). `LICENSES.txt` beside them holds the texts and says how each list was
  taken. Tests: `tests/test_claim_who_by_words.py`, 154 from the model's answer over one expert's
  Accept to the verdict, on a phone where the name is unknown, known and tied. One thing passes on
  purpose: "The text asking for 300 came from +16465550111", stated as differing from a text of
  another number, because the record holds the number. "3 days later" still passes on a record that
  has a date.
  The overseer's own attack on that build (sentences this thread had not seen) got 4 of 107 wrong
  ones through, and 5 of 113 of a second list; 16 of 16 right ones passed. Four kinds were closed
  after it: a phone as the doer of a record that it received ("the phone's user asked", "Exhibit 4
  texted"); the person a number is registered to ("the subscriber of +16465550133 asked"), which no
  record here shows; a role cut short ("Deft. asked"); and a word for a deal or a crime ("paid",
  "sold", "owed", "threatened", "negotiated", "begged" on "need 300 asap"), which is open unless a
  cited message has a word of the same verb ("arranged" also where the cited texts go both ways),
  and "agreed" is always open. One thing of the first kind stays
  on purpose: that a phone of the case by its name, or "the phone", sent a text may be stated as
  differing from a text it received, because the record itself says which side the phone was on.
  What it costs, both sets of 200: 0 wrong, 56 and 62 right (59 and 67 before); with the key 2 and
  17 (4 and 21 before). Run 3: 206 of 320 (227 before). Of the 1,387 right stored answers of before
  1,245 pass. Eight of our own right test sentences stay open and their tests say so: a word for a
  person that the message does not hold ("saying the man turned 21", "to call a lawyer"), a name
  nobody tied in what was told ("to meet SOLL at 5"), and "met".
  The duet's third review, 2027-01-01, broke that too: a name passed when its letters stood in the
  record's email address, handle, saved contact name or text ("Toby" on toby.m88@gmail.com), and so
  did a word that is also a thing ("QUILL saw the connect ask for 300"). Checker 0.15.1 no longer
  asks whether a word is a name. `core/audit/claim_doer.py` (new) is one rule, run after every other
  check. Each place for who sent, received, called, asked, used, owns or is behind something takes
  only: a name an expert tied to that account, or what the case calls the phone and the person
  stipulated to have had it; a whole number, handle or address as the record stores it; or a word of
  a closed list that names nobody ("the sender", "somebody", "the text"). Any other word there
  leaves the part open, as shown and as differing. A name of somebody tied to another account may be
  stated as differing where an expert tied every side of the record. What a message says of a third
  person is no such place, except after "from", "by" and "as". A word of the message itself counts
  only there, where the claim tells what was said: on "its smoke need 300 asap", neither "Smoke
  asked for 300" nor "The text asking for 300 was Smoke's" passes. A title before a tied last name ("Ms.
  Marsh" for a Toby Marsh) is open until an expert records it as that person's name.
  A time that ends the sentence ("asking for 300 on Thu") is the claim's own now unless the message
  says it ("at night" still passes on "need 300 tonight").
  The rule names places, and a place nobody has thought of is not checked by it, only by the word
  lists before it. Tried on 2027-01-01 through one Accept to the verdict, on a number nobody is tied
  to: the review's sentences and variants of them (0 of 742 passed), and 378 places with each of 128
  words for somebody (96,768 tries: 6 passed, all "the prior" before "request", "text" or "number",
  where it means the earlier one), and 423 places with each of 25 words the message itself holds
  (21,150 tries, none passed). A second session's own lists, about 6,000 tries of wordings not shared
  with whoever wrote the rule, let no untied name through but one nickname signed after a dash,
  closed since; of the words for somebody only "the contact" and "the party" passed, which name
  nobody. The first run of that second list had let 361 of 48,384 through,
  and the places it found were added, so these are figures for sentences the rule was fitted to.
  Tests: `tests/test_claim_doer.py`.
  What it costs, both sets of 200: 0 wrong, 47 and 53 of 100 right (56 and 62 on 0.15.0); with the
  key 2 and 13 wrong ones pass. Run 3: 180 of 320 (206 before). Of the 1,387 right stored answers
  1,055 pass (1,245 before). So about half of the right answers on sentences written by readers who
  had not seen the code reach the examiner, and the rest are left open. Of the 160 made-up wrong
  answers below, 67 still pass, after fixes made with them in hand.
  Right parts it holds back: a label the document gives a number ("CW-1", "the BUYER", "SUBJECT-2"),
  the name a phone saved for an account ("the contact saved as Mom"), a name the writer of a message
  gives, a role in what a text tells ("the driver called"), "Mr. Diaz", a service, a street or a
  group only the message or the chat's title names ("QUILL got a Lamp House code"), and an everyday
  thing the message speaks of where somebody may stand ("The picnic was announced by", "With the
  trailer stuck"). About 35 of our own test sentences of these kinds are open now and their tests
  say so. An expert has to tie the account to a person first before a part that names them can
  pass. The model may ask the examiner to confirm whose a number is; such a part passes once the
  examiner has tied the two.
  Practice after that, 2026-12-25, Opus 5.5 in Claude Code sessions, all 1,227 development claims
  read again with the prompt as it stands: 1 wrong (the disclosed one); right on 701 of 883
  answerable (79%). Some of the rest are open on purpose: no "never" or "first" over a partial file.
  The checker changed after that reading; every stored answer went through it again: 1,104 of 1,138
  right tries pass, and the one wrong.
  600 made-up answers by six agents who wrote and keyed them before opening the code, half of them
  wrong: the checker let 28 of 150 and then 27 of 150 wrong ones through when first shown them, and
  refused 29 and 32 right ones. After fixes made with those same answers in hand: 4 of 300 and 26 of
  300. On 45 newer wrong ones, 7 passed. So code alone does not catch every wrong answer.
  A fresh reader on 2026-12-30 (Opus 5.6, no model run, code unseen, on this checker with two of the
  next pull request's fixes in it) got 103 of 160 made-up wrong answers past it, 95 of them plainly
  wrong. So code does not stop most wrong readings: the person who reads the message is the check.
  A second reading of each checked answer by the same model, which could only turn a part to open,
  was tried on 1,227 stored answers on 2026-12-25 (Opus 5.5, session readers, no API): it turned
  43 right answers to open and stopped no wrong one, so it was left out.
- Open: Arsh signed the prompt, the privacy text, the CLAUDE.md line and rules 0.12.0 on 2026-12-29,
  after three missed runs: on for the v6 run, off for customers until v6 has passed. The rules, the
  CLAUDE.md line and the examiner's Accept that reaches a verdict are a PR of their own. The setup
  page's text on what a cloud case sends must name this step before any case turns it on. The first
  unseen test of the checker as it stands would be the paid check on 100 sealed claims. No real model has run the step in the
  app, so its quality there is unverified. A cloud request would carry search results: names, numbers, record ids (which
  hold the record's place in its file) and file names, more than the other steps send. The local
  model at its 8,192-token window has no room for this prompt: on synthetic case01 the step ends all
  20 claims with "no room" and asks it nothing, so today only a cloud case could use it.
  Still open, wrong ones that can pass: words told of a message that hold no name, figure, day or
  code are not all checked (a yard for a quarry when the quote stops before the word); the first and
  the later of two messages can be turned round; a missed call can be counted as connected; "all
  four were 150s" can pass on "two are 150s"; "$300" can pass on "300 fr", "AA batteries" on "AAA", and a mark such as
  "A-" on "B+"; "a zip" on "two zips", "a few dollars" on "a few hundred", "five five two one" on
  "five five one two", "miles away" on "5 mins away", "all week" on "mon and wed", "3:15 a.m." on
  "3:15".
  The kinds the
  ninth review found, with examples: a number in another role than the message gives it ("asking for
  7" on "need 10 have 7", "had sent $300" on "paid 200 owe 300", "missing 7 of the 10" on "got 7 of
  the 10", "asking for five" on "bring 4 or 5", "$200 by Friday" on "need 300 by friday, 200 by
  monday", "12 guys" on "room 12, 3 guys"); a named time or a clock that code does not know ("Saint
  Patrick's Day", "one weekend in March", "the second Wednesday in March", "the second quarter of
  2026", "springtime", "10:00 WAT"); one text on two records, in many wordings
  ("sent QUILL a text and asked for $300", "texted QUILL asking for $300 and where QUILL was", "in a
  single text asked QUILL where QUILL was and asked for $300"), and what a call is said to have asked
  ("phoned QUILL and asked for $300");
  and a count of all somebody did in other wordings ("Two calls were made by ADEYEMI", "a couple of
  calls", "dialed out twice", "was on five calls"). The examples are not the whole of any kind: other
  wordings of each pass too, and each review that wrote wordings against the code found others.
  Who did it, and whose a number is, are read at the places in a sentence that code knows (above), so
  a word for somebody in a place it does not know can still pass. A general word for a side ("the writer",
  "a participant", "his caller") says of nobody who they are, and passes. What a side is said to have
  done in a word that the message does not hold passes for everyday words: "the sender confirmed",
  "promised", "settled on", "offered", "warned", "instructed", "apologized" or "thanked" on "need 300
  asap" (refusing them turned away more right answers than were worth it; the person who reads the
  message is the check). 10,000 random sentences with
  a word for a person, a first name or a made-up name in them were tried on 2027-01-01, each on a
  text and a call of an untied number: no name passed, and 6 sentences with such a word did ("QUILL
  saw the help ask for 300", "The user texted QUILL as the carrier"). A 10,000 before them had found
  months and "My" as names ("QUILL was texted by Jan"), closed since. That counts random sentences
  from our own patterns: it is no promise about wordings nobody has tried.
  Still open, right ones that are held back: a number that "closed the deal with" somebody, or does
  another thing that is no word for a message or a call; "last" over a period on a phone that holds a message of
  another app with no usable date; a right sentence where code does not read on which side a name
  stands ("It was NOOR who asked for 300" on an untied number, "NOOR did the asking"), or that calls
  somebody by a word the record does not hold; a count split in two ("six by A and five by B"); an
  hour or weekday the message itself speaks of ("a ride on Monday"); "not", "last" and "came first"
  beside a record; a count with no days in its sentence in some wordings; "18 calls in total", "the
  first half of March" and most counts over "early March"; "a VIN ending in 4352", "a card ending in
  4242"; "NOOR sent three messages" where only the other phone is here; "Easter" and other feasts
  with no fixed day; "6/10" for a day; a number right after a short word that is no unit ("can 300
  work", "pay jim 300"); "Interstate 95" on "i95", "six foot two", "17 years old" on "shes 17", "three times" on "we
  went 3 times", "5512" on "five five one two"; counts "up to" or "from" a day "onward"; one text told beside another that "also did"; names and days in a message in other letters.
- Affects: privacy text (the signed rows on what a claim search would send); nothing else while off,
  and capabilities once turned on
- Status doc: pending: section 8, after the "Testability step" bullet and its go/no-go bullet, add
  the bullet "**Claim search (built, off, prompt signed 2026-12-29):** after an audit the case's model
  searches the records for each claim the rules leave Unproven and proposes what they show, part by
  part; code checks each answer, an examiner accepts or rejects each part on the claim page, and no
  verdict reads it (`core/audit/claim_search.py` 0.7.0). Nothing in the app or `mabillon audit` turns
  it on (#377)." Section 9, add at the end of the numbered list "**The claim search has not been run
  with a real model in the app.** At 8,192 tokens the local model has no room for its prompt, so
  the step gives a local case no answer (#377)."
