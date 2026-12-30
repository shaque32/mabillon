## 2026-12-25: The citation tracer reads the redrawn pages (0.9.0)
- Changed: this PR draws the app's pages again, and the tracer stops on a page it does not know. It
  now has a reader for each of these, which works the whole page out again from the case and holds
  every word, count, time, link and order against it: Case overview, the page before the report
  (`/report`; new to the tracer), a record's own page, Quoted messages, People and accounts, and
  Gaps (`eval/fidelity/read_overview.py`, `read_front.py`, `read_record.py`, `read_quoted.py`,
  `read_people.py`, `read_gaps.py`; what they share is in `case_standing.py`, `case_accounts.py`,
  `case_people.py` and `case_quotes.py`). Timeline, Claims, the claim pages and the report follow
  their new wording.
  On those six pages the checks that look for counts and times by their shape no longer run: the
  reader has read each one already. Tests plant a changed number, a stray word, a label and an
  extra element on every one of them.
  A claim page's line on its quotes ("Selection audit: ¶6 quotes 2 messages ...") was checked by
  comparing its counts with the drawn Selection page. The reader of the claim pages now writes the
  whole line again from the case (`CaseQuotes.noted`), so a wrong count in it is found as a line
  that does not match, no longer by the count check (`check_totals.py`).
  A box whose parts are read one by one must hold nothing else (`PageReader.shell`): before, a word
  or a screen reader's label added between two rows of a table could pass on a redrawn page.
  Every account of the case is held against the row it was read from, its identifier and its name;
  before, only the accounts a record names were.
  With #398, #399 and #403 taken in, it also reads on the new pages: the time zone question on Case
  overview, a phone each, with its form or its answer; the next step while a result waits for that
  answer, there and on the page before the report; the line for a claim no check settles; that a
  record holds two texts, on the record's page, beside its neighbours and under Quoted messages;
  and, on the record's page, everyone a call or a record that writes its sides twice names, and a
  call's two lengths. On People and accounts it counts such a record for everyone listed on it.
- Where: PR #397
- Verified: 2026-12-25, this PR at 8c017632, cloud container, $0: 1,050 pages of the three public
  development phones (v5 384, Android 13 307, iOS 15 359), drawn at 8c017632 from the case databases
  of #394's last replay (5720a384). v5: 0 mismatches. Android 13 and iOS 15: one fault each, a real
  one in the page: Case overview's file list printed "None" where a file states no tool version
  (fixed in this PR). All 2,522 accounts match their rows.
  With #396, #398, #399 and #403 taken in, a cloud container, $0: 965 pages of those phones audited
  and drawn at d96ab779 (2026-12-29: v5 312, Android 13 302, iOS 15 351): 0 mismatches. At
  f3090e97 (2026-12-30): 962 pages (v5 312, Android 13 299, iOS 15 351), drawn from cases audited on
  #403's head c4bc82cd: 0 mismatches. The three pages fewer are the evidence of D148, which #399 no
  longer tests. At 7d863754 (2026-12-30): the same 962 pages, 0 mismatches; drawn again at
  ae11ba1d, this PR's last code, their words are the same.
  What the code says since f3090e97 of a verdict an expert set shows on none of them, as nobody
  has decided anything in these cases: it rests on its own tests.
  Counts and numbers changed on purpose, one at a time (2026-12-30): in a claim page's line on its
  quotes, wherever it stands on the demo case and the three phones (at a9f6cc36), 262 on 92 pages;
  elsewhere on the phones' pages, a random part of the numbers there (at 65766235), 6,226. Each
  one was found.
  tests/test_fidelity_*.py and test_check_counts.py at 7d863754: 458 passed.
- Open: `/run`, `/request-letter`, `/selection/context` and the Exhibits screens are not read, nor
  Set up, Audit log, Activity and Help. On People and accounts: an account question with records for
  and against (`/identities?link=`), another name given to a person, a name set aside, and a case of
  more than three phone files are not known, and fail; so does a claim on a paragraph that runs over
  two pages. It still knows only a case in which nobody has decided anything. Times the pages give
  on this computer's clock are worked out on the clock of the computer that runs the tracer, so both
  have to be in one time zone.
- Affects: none (evaluation only)
- Status doc: pending: in the header's "Verified on" list and in the version list, the citation
  tracer's version becomes 0.9.0, with #397 added after #394.
