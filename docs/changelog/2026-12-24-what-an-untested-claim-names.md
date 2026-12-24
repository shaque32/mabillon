## 2026-12-24: An untested claim's page lists what Mabillon picked out of it, and the rest (#377)
- Changed: a claim no check could be set up for ("Unproven, not tested") said only that code could
  not set it up. Its page now also says that no record was searched and none is shown, and lists in
  a closed fold the names known in the case, phone numbers, dates, times, apps and quoted words
  Mabillon picks out of the claim, each as written with the words that limit a date or time; then
  every other word that is not a plain one. No name, number or app is joined to another. It says
  that the words are the claim's own and not findings, and that none was checked. Code only
  (`core/report/claim_words.py`, 0.1.0): it reads the claim and the case's names, no message or
  call, uses no model and stores nothing. `core/timeline/stated.py` gains `clock_times`, used only
  here.
  An earlier version of this PR (6f4b32e5) also searched for and showed up to five records near the
  claim. It is not in the product: see Verified.
- Where: PR #377
- Verified: tests/test_claim_words.py. The version with records was judged blind four times, two
  fresh readers each, cloud container, 2026-12-24. Run 4, the last, on 224 newly written claims:
  10 panels (4.5%) misleading by either reader, under the 5% bar, but 1 wrong party and 3 wrong
  dates in what it searched for, where the bar was 0. It missed, so records were left out, as agreed
  before the run. Runs 1 and 3 missed too (6.2% and 10.3%), run 2 passed (2.9%).
  The lists: two fresh readers on 112 of those claims, one pass, found an ordinary word and an
  adjective picked as apps and several split dates. These were fixed and the labels reworded.
  A third fresh reader then saw 20 other claims: on all 20 the page read as "nothing searched,
  nothing checked", none as "not in the phone". They found "from May 8" reading as a span and a
  missed day before a colon, and asked for the closing sentence. All three
  are fixed, not read again.
- Open: whether the lists help a real examiner is not measured. A name the case does not hold is
  listed with the rest, and so may be a short or lower-case name. Records may come back in their own PR
  after a new blind check on 400 new claims.
- Affects: capabilities (review screen only); no verdict, check, stored row, report or privacy
  change
- Status doc: pending: in the section on the review screen's claim page, add: "An untested claim's
  page lists the names, phone numbers, dates, times, apps and quoted words picked out of the claim,
  and the words that were not; code only, no record searched or shown, not in the report (#377)."
