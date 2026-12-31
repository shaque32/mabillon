## 2026-12-30: Every word of a claim is read by a check, or code does not decide the claim (#413)
- Changed: a claim's checks read its parts (who wrote, when, on which app, how many), and a part no
  check held was dropped without a word. "REYES sent (quote) from (646) 555-0177" was Supported by a
  message from another number, and "since March 12" was decided by the day the model chose.
  The rule: each word outside quotes is one that changes nothing (one closed list), one a check
  used, or left over. A left-over number, name, date, app, denial or limit leaves the claim not
  tested, and the reason names the words. Any other leaves it to the expert. A check that fails
  beside a left-over word never contradicts the claim.
  Times: a range is tried on each other range its words may mean ("before March 12", a day with no
  year), and the claim is not tested when the answer changes; the reason says which words leave it
  open, or that a record falls in the last minute or day they name. "About 9:00 p.m." still passes
  within 8 minutes, the reading the case01 sheet signs; a record 9 to 30 minutes off now leaves it
  open instead of contradicting it, at the end that says "about" ("between approximately 9:00 and
  10:00 p.m." says it of both).
  Calls: "spoke by phone" needs a call that was answered and is no voicemail. A call that falls
  short of a round length ("two minutes", "half an hour") by at most 5%, or 5 seconds, leaves the
  claim open; a length with seconds stays exact. "Half an hour", "an hour" and "two hours" are read
  to the minute, as "30 minutes" is ("half an hour" was Supported by a 58-minute call); a call up to
  a quarter longer leaves the claim not tested, and the reason names the call. "Half a minute" is not read.
  Apps: "a LINE call" is no ordinary phone call, and "on Chat", "on Messages" and "on Threads" name
  an app.
  Years: "December 31, 9999" in a claim, or as an event's day, stopped the page or the audit; such a
  year is now not read, and the reason says so. A day with no year ("On June 2") is not tested where
  its paragraph states another year ("FY2025", "30MAY25", "last year", "25-cr-00123"), with a loose
  time beside it too ("Shortly after 9 p.m. on June 2"). A date of
  birth, a vehicle's or a weapon's model year, and a badge, report, exhibit, room or suite number do
  not count as one (`core/audit/year_words.py`).
  Messages: a claim that calls a message a reply is decided by code only when the other side wrote in
  the same conversation in the 24 hours before; otherwise it is the expert's.
  Two approximate ends: "between approximately 9:00 and 9:05 p.m." moves each end from its own time.
  Before, a time within 15 minutes of both ends moved both, so a message at 8:32 p.m. was called wrong.
  Reasons: a claim left undecided by words no check read, by a time range or by a call's length says
  that the records were searched, in place of "no record was searched".
  Near misses: a message up to half an hour from a time the claim calls approximate is not named as
  one, and a call there keeps one on another day from being named.
  Tests that pinned the old reading of "about", of a reply and of "half an hour" were changed for
  this (`tests/test_account_names.py`, `tests/test_assumption_filler.py`, `tests/test_written_to.py`).
  `tests/test_agent_fail_confirm.py` now edits its claim with words that code reads.
  The phone a claim says a message was sent from must be the writer's.
  A claim on which Mabillon's own code fails is listed as not tested, and the audit goes on.
  New: `core/audit/whole_claim.py`, `core/audit/range_words.py`, `core/audit/year_words.py`.
  Versions: report 0.62.0, filler 45, testability 0.8.0, pipeline 0.2.2, time 1.6.12, caller 1.2.9, count 1.6.11, absence 1.4.8,
  nearest 1.1.8.
- Where: PR #413
- Verified: `tests/test_whole_claim.py` (765 tests, each fault beside a neighbour that must stay
  decided) and `tests/test_errored_claim.py`. Free replay (no model call, cloud container,
  2026-12-30), against the same code without this change: 663 stored claims and 181 signed ones. Two
  wrong Supported are gone, every Contradicted and every right Supported stays, and no signed claim
  moved. Two claims are newly not tested, for the words "jr.parts.nyc" and "Lars". Claims
  checked by code alone went from 162 to 160. On the practice phones imported again by this code
  (iOS 17, Android 14, Android 13, iOS 15; 406 stored claims), no verdict changed. Three rounds of fresh sessions tried to break it; every
  wrong verdict in plain wording they found has a test; what later reviews found and is not fixed is under Open. Eval (model-free, cloud container,
  2026-12-30): case01 accuracy 1.00 with review and 0.55 without, case02 0.90 (aggregate only),
  case03 0.71, case04 0.54, case05 0.52, case06 0.50 on the signed sheets with no expert; 0 false
  supported in all. The same as before this change.
- Open: a record at exactly 10:00:00 p.m. counts as inside "between 9:00 and 10:00 p.m."; these stay
  not tested though a reader could settle them: "one message", "a single message", "a
  second call", "REYES or DIAZ", "3/12/26", "in March of 2026", "local time", and a day with no year
  where its paragraph states another year (above), or names its one year only as "the 2026
  seizure".
  A number that is no year can do the same, in a paragraph with one year: "Unit 2025", "PO Box 2025",
  "ext. 2025", "ID 2025", "star 2019", "Detective #1925", "Highway 1925", "Interstate 2025", "20-25
  people".
  Other ways to write another year still get through. Beside one, code reads the day in the year the
  paragraph states, so the claim can be Supported or Contradicted from the wrong year; the page shows
  the full date searched. The kinds known: digits of another script ("٢٠٢٥"); roman numerals in small
  letters or with dots ("mmxxv", "M.M.X.X.V."); hyphens throughout ("two-thousand-twenty-five"); FY
  and quarters with a dot, a space or "of", and other prefixes ("FY.25", "F.Y. 25", "Q3.25", "Q4 of
  25", "SY25", "YE25", "FFY25"); a month and a year run together or reversed ("Sep25", "SEP 25",
  "25SEP", "05302025", "12/25"); other apostrophe marks ("′25", "ʼ25"); case and docket numbers
  ("CR-25-1234", "25cr123", "Docket 25-1234"); months, seasons and periods told from another date
  ("last March", "the previous summer", "twelve months earlier", "two summers ago").
  A claim with two quotes, one failed and one read by no check, can be Contradicted on the failed one.
  Contrived wordings that can still be read wrongly: "with
  each other" of messages in a group, "wrote (quote) with PETROV", and "between March 10 and March 12"
  for a record on one of those two days (read as inside).
- Affects: capabilities (fewer wrong "supported" and wrong "contradicted"; some claims are now not
  tested, with the words that caused it).
- Status doc: pending: section 2, other versions: the numbers above. Filler 45: a claim with a word no
  check reads is not tested and names the word. Checks: a time called approximate and a round call
  length leave a near record open instead of contradicting the claim. Pipeline 0.2.2: an error on one
  claim leaves that claim not tested and does not stop the audit.
