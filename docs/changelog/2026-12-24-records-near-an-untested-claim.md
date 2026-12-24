## 2026-12-24: An untested claim's page shows the records nearest to it (#377)
- Changed: a claim no check could be set up for ("Unproven, not tested") showed the examiner no
  record at all. Its page now opens with "Records near this claim": up to five records (messages,
  calls, saved contacts) closest to what the claim names, each as observed, with its source row, the
  phone's own time and zone and its text verbatim; what the search looked for (phone, party, app,
  time, quoted words, file, direction, kind); every word of the claim it did not use; quoted words
  no message holds; an account that shares a name with the claim's person but is not tied to them;
  and the files searched. When nothing is close it says so and that this does not mean it did not
  happen. The search is code only (`core/report/records_shown.py`, 0.3.0), with no model call. It
  runs when the page is opened and stores nothing. The open case's messages and calls stay in memory
  between pages, are read again when any of them changes, and are dropped when the case is closed or
  locked; names, links, owners and time zones are read afresh for every page. It never says a record
  matches or differs, gives no count and no score. The page's "Not tested" line now says "no check
  was run" in place of "no record was searched", which the panel above it would contradict; the
  stored row and the report keep the old words. `core/timeline/stated.py` gains `clock_times`, used
  only here.
- Where: PR #377
- Verified: tests/test_records_shown.py. Every check line of the 663 stored claims
  (validation/coverage-recount) byte-identical to main eca12685. On the untested, answerable claims
  of the three development phones, records that decide the claim (signed key) are in view for 85 of
  94, was 0. Blind check, two fresh readers with no key judging each panel, cloud container,
  2026-12-24: run 1 on 225 claims of synthetic case03 to case06 missed the bar (14 panels, 6.2%,
  misleading by either reader; the bar was under 5%). The causes were fixed. Run 2 on 240 other
  claims, of the same three phones, passed: 7 panels (2.9%) misleading by either reader, no wrong
  party, phone or date in what it looked for. The faults named in run 2 were then fixed too, and
  those fixes were checked by one reader (the author), not blind. On a synthetic phone of 200,000
  messages and 20,000 calls (same container) the panel adds 1.3 s to the first claim page opened and
  at most 0.43 s to later ones (0.63 s when the case is encrypted), about 160 MB. The faster reader
  gives the same records as the one before it on 639 claims.
- Open: whether an examiner settles more claims with these records is not measured. The report is
  unchanged and still says "no record was searched" for such a claim, where the page now says "no
  check was run"; a later change brings the report in line and prints what was looked for. The
  search does not check who sent or called whom, and says so. A party with no confirmed account is
  not searched for.
- Affects: capabilities (review screen only); no verdict, check, stored row, report or privacy
  change
- Status doc: pending: in the section on the review screen's claim page, add: "An untested claim's
  page shows up to five records nearest to what the claim names, what was looked for and every word
  of the claim not used; display only, code only, stored nowhere, not in the report (#377)."
