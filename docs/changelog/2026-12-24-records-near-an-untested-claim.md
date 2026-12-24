## 2026-12-24: An untested claim's page shows the records nearest to it (#377)
- Changed: a claim no check could be set up for ("Unproven, not tested") showed the examiner no
  record at all. Its page now opens with "Records near this claim": up to five records (messages,
  calls, saved contacts), each as observed, with its source row, the phone's own time and zone and
  its text verbatim. Beside each one: who it is with, what found it, and what the claim names that
  it does not have (a person, a day, an app, a kind, the quoted words). Around them: what the
  search looked for (phone, party, app, time, quoted words, file, direction, kind); every word of
  the claim it did not check; quoted words no message holds; what none of the records shown fits;
  a name more than one number has; two calls that may be one stored twice; and the files searched.
  A record must have every person the claim names who has an account on that app, with these
  exceptions: it holds the quoted words, it falls within 2.5 minutes of the time stated, or the
  claim names three or more people. Records on another day (up to 31 days off) show only when none
  on the day has the rest, and say "Not on". When nothing fits it says so and that this does not
  mean it did not happen. The search is code only (`core/report/records_shown.py`, 0.4.0), with no
  model call. It runs when the page is opened and stores nothing. The open case's messages and calls
  stay in memory between pages, are read again when a file of the case changes, and are dropped when
  the case is closed or locked; names, links, owners and time zones are read afresh for every page.
  It never says a record matches or differs, gives no count and no score. The page's "Not tested"
  line now says "no check was run" in place of "no record was searched", which the panel above it
  would contradict; the stored row and the report keep the old words. `core/timeline/stated.py`
  gains `clock_times`, used only here.
- Where: PR #377
- Verified: tests/test_records_shown.py. Every check line of the 663 stored claims
  (validation/coverage-recount) byte-identical to main eca12685. On the untested, answerable claims
  of the three development phones, records that decide the claim (signed key) are in view for 79 of
  94, was 0 (85 before records with the wrong person or app were left out). Blind checks, two fresh
  readers with no key judging each panel, bar under 5% misleading by either reader, cloud
  container, 2026-12-24: run 1 missed (6.2% of 225), run 2 passed (2.9% of 240), run 3, on 224
  claims newly written by sessions that never saw the tool, missed (10.3%). The panel was then
  reworked; one fresh reader found 2.7% and 1.3% misleading on two sets of 224 development claims.
  A last blind check on new claims decides whether records are shown at all.
  On a synthetic phone of 200,000 messages and 20,000 calls (same container) the panel adds 1.3 s
  to the first claim page opened and at most 0.65 s to later ones, about 160 MB.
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
