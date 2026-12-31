## 2026-12-30: The pages count the AI's answers as they are, and name the records it did not answer about (#408)
- Changed: what the claim page, the audit page and the report say about the AI's answers. No
  verdict rule, check, prompt, contract or table changes.
  - An "irrelevant" answer that quotes no words is a valid answer (the signed prompt allows it).
    It was stored as `quote_failed` and counted as a failure, so the audit page said that most of
    the AI's answers "could not be used". It is now stored as `ok` and counted as irrelevant.
  - A claim names the records the AI gave no usable answer about (a refusal, a broken answer, a
    quote that is not in the record), on its page and in the report, ten at most, with the rest in
    the audit log. The page said only "No relevant evidence items". A reproducibility bundle holds
    the records its report names, and a re-run of the rules keeps the list.
  - The audit page counts questions: "4 of the 40 questions put to the AI got no usable answer".
    An audit made before this logged one number for both kinds, so its pages say "not kept:
    irrelevant, or failed a check" and claim no more.
  - "local AI reviewer" is "AI reviewer" everywhere: in a case on cloud AI it is not local. The
    demo's banner and the Claims page say "the AI" for the same reason.
  - "Mabillon found 4 records it reads as support" counted a record once for each part of the
    claim it was read against. It counts records now, on the claim's page and in the report, and so
    does the line on records that contradict a claim.
  - The bar on every page said "On this computer", with "Every model step runs on this computer",
    on a case whose questions had gone to Anthropic, when it was opened with no key or had been
    moved back. It says so now only when the case's log holds no question sent to the cloud;
    otherwise "Cloud AI used", with "Questions from this case were sent to Anthropic." Set up, the
    Case page and Help say the same, a choice of where the AI runs is told as one "from now on",
    and with no case open the bar says nothing of it.
  - A model's quote in Chinese, Japanese, Thai, Lao, Khmer or Burmese may start and end inside a
    run of letters, because these scripts put no spaces between words: such quotes were thrown
    away as cut words. A number is still never cut, nor a mark from its letter, and scripts with
    spaces (Korean too) keep their rule.
  - Lines that were true when the audit ended and not after the examiner's next step:
    - The report's Limitations said a claim "was audited" by a phone's name, an account's or a
      person's other name, a phone's time zone or an account link given after the audit. They say
      now that the audit ran before it was said.
    - With every stipulation of who used a phone withdrawn, the report said none "was recorded",
      beside verdicts that rest on one. It says none stands, and names each one withdrawn after
      the verdicts were set.
    - A claim no check could test stayed under "Needs you" after its verdict was confirmed or
      overridden, on Claims and the Case page but not in Report. Every page counts the same claims
      now, a verdict to re-run too, and the count reaches zero.
    - A claim leaves the count once its verdict is confirmed or overridden, whatever else it
      holds. Between a decision and the re-run, step 6 on the Case page and in Report left out
      the verdicts to bring up to date: it gives the same number as Claims now, and says how many
      claims wait only for the re-run.
    - After an override of a claim a check had contradicted, its page printed the run's own note
      (a rule's name and a command) and dropped the check's records. The page and the report say
      in plain words what the check found and that an expert set the verdict instead; the page
      keeps the records. The report prints no command and no rule's name beside any claim a check
      decided; the run's log and the appendix keep the exact words. A record from a sheet whose
      name holds a space ("Call Log") that speaks against a claim reads in plain words too, where
      the claim page and the report printed the rules' raw line with its id.
    - Records that read alike (two saved contacts of one name) were numbered afresh in each line of
      a claim's reasons, so once one was dismissed for one part, "(1)" was one contact in one line
      and another in the next. A number is one record through the whole claim now, the same on the
      claim's page and in the report, and the appendix prints it beside the record's id.
    - The report no longer fails to open on an account link confirmed with no saved time (a fault
      of this branch, never on main).
    - "No expert or counsel has accepted supporting evidence on an observed phone record yet" is
      about a record "that counts for this claim": an expert may have accepted one the count check
      does not name. The rules file's own sentence, in the report's appendix, needs Arsh's signature
      (`PROPOSED_CHANGES.md`).
    - "Every record is decided" is said only when it is; else how many on settled claims are not.
    - A decision is not said to be yours when another expert made it; an answer on a near miss is
      not called a failed check; a verdict that stayed the same after a re-run is not said to have
      changed; a claim reworded or put back is not called added; "Audited" keeps the audit's day
      when the rules run again later.
    - A quoted message with no time is not said to have no other message around it.
    - Two phone files of one name are told apart in an encrypted case as in a plain one. The log
      shows a claim in the words that were accepted. Settings says a case with its own key keeps
      it. A claim's page gives back what was typed in a form it refused.
  - Versions: report 0.65.0, quote check 1.2.4, pipeline 0.2.4, citation tracer 0.21.0 (it reads
    each new line, fails a changed one, and holds the bar to the log).
- Where: PR #408
- Verified: 2026-12-30, cloud container, $0, no network. `tests/test_ai_answers.py` (42 tests)
  builds synthetic cases with irrelevant, refused, broken and made-up answers; its tests of each
  fix fail without it. `tests/test_where_the_ai_ran.py` (13 tests): sent and no key; sent, then
  moved to this computer; never sent, with and without a key; sent and key set.
  `tests/test_lines_that_went_stale.py` (33 tests): a finished case, then each next step;
  one case walked through accept, dismiss, reopen, near miss, re-run, confirm and override, with one
  number on every page after each.
  A reviewed copy of the Android 13 practice case (made-up examiner): Claims and the Case page
  said 91 claims need you and Report said 89; all four pages say 89. The iOS 15 case two thirds
  decided and not re-run: 76 on every page (step 6 said 74); all decided and confirmed: 0 (was 2).
  Three public development phones audited again from stored answers, main
  `2342b3c6` against this branch, 406 claims (v5 150, Android 13 150, iOS 15 106): every verdict,
  evidence item, check result and assumption is the same (run before the last wording changes,
  which touch no audit code). Answers counted as failed: 1,597 to 6,
  770 to 8 and 1,256 to 8.
  Joined with the pull requests before it (#419, #411, #413, #416, #417) on 2026-12-31: the 307
  test files that touch the pages, the report, quotes, reviews or the tracer pass (about 29,900
  tests), but one that needs the `anthropic` package this container does not have.
- Open: a claim's line "N retrieved records were labeled irrelevant" still counts only the stored
  ones, which quote words. The fixed checks (sender, time) still find a quoted message in those
  scripts only by its whole text: a claim quoting part of one reads "None found" and stays
  Unproven. No test used a real Chinese or Japanese phone.
  A model's quote in Thai or Lao may start right after a vowel that is written before its
  consonant, so "leg" can be cut out of "he"; the quote is still word for word in the message.
- Affects: capabilities (quotes in scripts without spaces; which records to read by hand)
- Status doc: pending: in the version lists, report 0.65.0, quote check 1.2.4, pipeline 0.2.4 and
  citation tracer 0.21.0; in the pipeline table, step 9 (Quote check) add "an irrelevant answer
  that quotes no words is valid and counted as irrelevant; a quote in a script without spaces may
  start and end inside a run of letters; the claim names each record with no usable answer".
