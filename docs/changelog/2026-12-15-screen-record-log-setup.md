## 2026-12-15: Review screen: Case record line, Audit log and Activity in sentences, claims table folded on Set up (#310)
- Changed: last of the four screen PRs from the noise audit (plan: `baker/plans/app-noise.md`
  in the project files). Screen only: nothing under `core/` changes, nothing is stored, hashed
  or exported differently, and the report is the same (REPORT_VERSION is not changed here; 0.44.0 on main 4689d92).
  - Case page: the Record block was a five-row table (run id, stored start time, versions,
    audit log, flags). It is now one line
    ("Audit run Nov 25, 2026, 9:29:01 AM UTC (how it ran) · rule version 0.7.0 · audit log
    verified, 159 entries · 0 flags") with the same table one fold away ("Record details (run,
    versions)"). After a re-run of the verdict rules the line gives the time of the audit the
    evidence came from, then the re-run's. The chain of custody table words a file's kind, coverage and extraction as the
    report words them.
  - Audit log: each entry showed its action id and the start of its JSON payload. It now reads
    as one sentence (`ui/log_words.py`: "Accepted an evidence item on claim C05: ...", "Read
    item1.xlsx: 1031 messages, 18 calls, 8 contacts.", "Re-ran the verdict rules on the stored
    evidence. No model ran."), with its time to the second in reading words. The stored entry,
    which the hash chain covers, is in the row's "Full entry" fold: the action id, the time in
    full and the whole payload. An action with no sentence shows its action id and the start of its stored payload, as
    before. Text
    a source or the case holds (a name, a label, a file name) is shown as cited text, and a
    reason or note an expert typed as their own words, as the rest of the screen marks it. A
    sentence says only what the entry holds: an override says what the verdict was (the stored
    one, which after an earlier override is not the rules' own); the audit run's entry, which
    carries the run's start as its time, says so and gives the finish time; a flag is worded by
    its kind; a counter-search that found nothing says what was searched, in the entry's own
    words; an exhibit match names the files it was matched against; a carried decision is an
    override when it has a note, as `core/review/status.py` reads it. A format check says the
    notice the entry stored (`core/ingest/tested.py`), word for word, with what the tested set
    did not cover ("Counts not yet compared with Cellebrite Reader. Not tested on your case
    data."); the sentence never says "tested" in words of its own, and an older entry with no
    notice gives the format only. An audited claim's entry says when nothing was checked for
    the claim or its evidence was not labeled, and points to the full entry for the reason.
    An import's row digest (`import.rows`, added on main after this PR opened) reads "Logged
    hashes of the rows stored from item1: 2124 rows in 9 tables."; the hashes are in its fold.
  - Activity: an expert's action reads as the same sentence without the reason the person gave
    (the Audit log has it), so a row stays short; times read as on the Audit log. An action's
    item id takes the room of the time-on-page cell, which only a page view fills.
  - Names: a flag, an identity decision, a stipulation and an exhibit name an expert by name
    alone ("Rejected by Dana Reyes") in place of the stored "expert:Dana Reyes" (an expert whose name is a role word, or holds
    a colon, keeps the stored form). An evidence
    item's review line is not changed here; the claim page layout change words it. Any other
    reviewer (counsel, the AI reviewer, the system) keeps its role, so counsel never reads as
    an expert; the Audit log's Actor column still shows the stored actor. The report is not
    changed: it still prints the stored form (its stipulation line begins "expert:Dana Reyes
    stipulated on"), so the screen and the report name an expert differently until a report
    change, which needs a REPORT_VERSION bump.
  - Set up and run: after a finished audit with no proposed claim, the claims table folds under
    one line ("23 claims: reword, reorder or remove one"). The screen runs no scripts, so a
    form inside the fold returns to `/setup?claims=1`, which draws the table open at the row; the page view is stored as a view of `/setup`, as
    before, with `claims` left out of it.
    A proposed claim, or any running job (the page reloads itself then), keeps the table in view.
- Where: PR #310 (branch `claude/project-thread-4qhfdg`, built on main 87153df and merged with main 4689d92 on 2026-12-16,
  after the Timeline and Gaps change #291 and the ease-of-use change #293).
- Verified: `tests/test_screen_log_words.py` (59 tests, synthetic demo case, cloud container,
  2026-12-15): each sentence against its payload; a claim id with colons read out of an
  evidence id and a verdict id; counsel's acceptance worded as counsel's; a format check's
  row equals the stored notice for a tested format, cites the stated version of an untested
  one and never says "tested with Mabillon" on its own; a
  banned word in a name appears only as cited text and one in a typed reason only as the
  expert's own words; an unknown action, a payload
  that is not an object and unreadable JSON fall back to the action id; every row of the demo
  log carries its stored action id, full time and payload in its fold; every action the demo
  writes has a sentence; the Record fold keeps the run and version rows; the claims table
  folds after the audit, opens with `?claims=1`, and stays in view while a claim is proposed (its row's forms come
  back with `?claims=1`, so deciding the last one leaves the table open at the row);
  Activity says a step without its reason and the Audit log says it with the reason.
  Measured on the scripted demo case in headless Chromium (cloud container, 2026-12-15, main
  87153df against this change before it took main 4689d92, each on a freshly built demo case,
  1440 px wide, then 390 px; main now logs one more entry for each import, on both sides):
  Audit log 14,072 to 11,976 px tall (26,208 to 21,348); Set up and run 4,350 to 2,890 px
  (7,688 to 4,137); Case page at 390 px 1,382 to 1,171 px; Activity is about 2% longer, 6,515
  to 6,635 px (12,717 to 12,797). No page scrolls sideways.
  Unverified: no examiner has used the new pages.
- Open: the Set up page's model step is not folded, because it holds the cloud consent wording.
  A sentence uses only the payload fields today's code writes; an entry from an older build
  with other fields reads shorter, with the stored entry in its fold.
- Affects: the review screen's wording and layout only. No capability, verdict path, model,
  privacy or network use, benchmark or customer-facing claim changes.
- Status doc: no change
