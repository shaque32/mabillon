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
  - Versions: report 0.65.0, quote check 1.2.4, pipeline 0.2.4, citation tracer 0.21.0 (it reads
    each new line, fails a changed one, and holds the bar to the log).
- Where: PR #408, held for Arsh's yes
- Verified: 2026-12-30, cloud container, $0, no network. `tests/test_ai_answers.py` (41 tests)
  builds synthetic cases with irrelevant, refused, broken and made-up answers; its tests of each
  fix fail without it. `tests/test_where_the_ai_ran.py` (13 tests): sent and no key; sent, then
  moved to this computer; never sent, with and without a key; sent and key set. Three public development phones audited again from stored answers, main
  `2342b3c6` against this branch, 406 claims (v5 150, Android 13 150, iOS 15 106): every verdict,
  evidence item, check result and assumption is the same. Answers counted as failed: 1,597 to 6,
  770 to 8 and 1,256 to 8.
- Open: a claim's line "N retrieved records were labeled irrelevant" still counts only the stored
  ones, which quote words. The fixed checks (sender, time) still find a quoted message in those
  scripts only by its whole text: a claim quoting part of one reads "None found" and stays
  Unproven. No test used a real Chinese or Japanese phone.
- Affects: capabilities (quotes in scripts without spaces; which records to read by hand)
- Status doc: pending: in the version lists, report 0.65.0, quote check 1.2.4, pipeline 0.2.4 and
  citation tracer 0.21.0; in the pipeline table, step 9 (Quote check) add "an irrelevant answer
  that quotes no words is valid and counted as irrelevant; a quote in a script without spaces may
  start and end inside a run of letters; the claim names each record with no usable answer".
