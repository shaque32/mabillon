## 2026-12-22: The citation tracer accounts for every word of the pages it reads and fails on what it cannot read (0.5.0) (#376)
- Changed: since the redesign (#346, #350) the tracer (`eval/fidelity/trace_citations.py`) read no
  message bubble on a claim page and still reported "0 wrong". Version 0.4.0, an earlier unmerged
  state of this PR, taught it the new cards, the check sentences (`check_statements.py`) and the
  counts (`check_counts.py`, `check_totals.py`), and another session's own planted errors then got
  past it (258 of 780): it only checked what it looked for. So 0.5.0 turns that round. Every visible
  text of every page it reads must be a field of the record it belongs to (compared as a whole row,
  with its side, direction and order), a fixed sentence of Mabillon's with each slot checked, words
  of the document, or a model's or examiner's stored words. Text that is none of these is "unread
  text" and fails the run; so do "wrong text", "missing text" (a sentence, row, block or whole page
  that should be there), and a check that an exception ends. That includes a word beside the cells
  of a table or the lines of a list that a rule compares, and a label on any element; and a case
  with no verdict fails every page, for want of an audit to read it against. New files:
  `read_words.py`, `read_*.py`, `page_sentences.py`, `page_floor.py`, `case_*.py`, `import_lines.*`.
  Every record of the case is now checked against its original row, not only the cited ones, with
  its direction and its parties' names. A UFDR is read as a stream: 1.9 GB of memory for Android 13,
  not 6.9 (one run each, cloud container, 2026-12-22). The planter (`plant_faults.py`, and
  `plant_words.py`, new, which knows nothing of how a page is built) has 50 kinds of fault on every
  kind of page it reads and fails when a kind has nowhere to be planted.
- Where: PR #376
- Verified: free replays of the three public development cases (v5's two phones, Android 13, iOS 15;
  $0, cloud container). As it is now, on the pages of main eca12685, 2026-12-24: 0 mismatches of any
  kind on the 1,463 pages; 3,682 of 3,683 planted faults caught page by page, 50 kinds, 25 or more
  of each where the pages have the place for it (the one missed is a form's label "Reason" beside an
  identical one); and 6,850 stray sentences and 7,425 stray labels put inside elements picked at
  random on those pages, each one a fault. The minute the report says it was made must be its log
  entry's, or the minute 10 seconds or less before that entry, since the report is begun before it
  is logged: 26 stored reports of these cases keep to that, and 182 times 1 to 60 minutes early,
  planted in them, were each a fault. An earlier state of this PR, on main 906655e3,
  2026-12-24: 0 mismatches of any kind on the 1,463 pages, and 3,531 of 3,532 faults planted with a
  new seed caught page by page. The one missed was a record a lead in the report gave twice: the
  whole run catches it, by holding the report to the claim's page, and the report alone now does
  too. On main eca12685, with the new app look (#373), 2026-12-24: 0 mismatches on the same 1,463
  pages. On 2026-12-22, on main 5fce26e6 with #370, #371 and #372 merged locally: 0 mismatches,
  every planted fault caught, 25 or more of each of 48 kinds on each case (1,228 on v5, 1,225 on
  Android 13, 1,226 on iOS 15), the 258 faults 0.4.0 missed, planted again in 830 places, all
  caught, and one number in every form of words on every kind of page, raised by one, all caught
  (456, 514 and 564 forms). Another session re-ran that build with its own faults, 5 of the 18 kinds
  in its second set never shown to the tracer's author: 864 of 864 and 780 of 780 caught, and its
  separate check found 0 wrong of 76,425 facts shown. What a changed word can still get past is a
  form's label shown several times on a page, and no claim about a record. On main d3821161 the
  wrong facts were 41 false check sentences on 11 claims, one name in lower case and two wrong
  counts, which #370 and #372 fixed.
- Open: the Set up, Exhibits, Audit log, Activity and Help pages are not traced. A reworded page
  sentence now fails the run until the tracer is taught it, which is meant; it already reads the
  Claims headline of #373. The reader knows the pages of LEAPP and UFDR cases with no review
  decision. On other pages (Excel reports, a case after a review) it reports unread text, which
  fails the run and is not a wrong fact. The length of the audit log is checked as a range and for
  agreement within a page, since the log grows as pages are opened. "About 17 minutes before"
  inside a model's rationale is the model's own and is only compared with the stored rationale.
- Affects: none (evaluation only)
- Status doc: pending: in the header's "Verified on" list and in the version list, "citation tracer
  0.3.0" becomes "citation tracer 0.5.0", with this PR's number added after #331.
