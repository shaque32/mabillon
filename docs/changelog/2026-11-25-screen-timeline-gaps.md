## 2026-11-25: Review screen: Timeline rows and Gaps cards in reading words (#291)
- Changed: third of the four screen PRs from the noise audit (plan: `baker/plans/app-noise.md`
  in the project files; the first two were #277 and #280). The Timeline printed, on each of its rows, how the date was read, a
  "Phone records" label, a "derived" label and every record's stored time, printed time, locator
  and record id; each Gaps card led with two full timestamps and repeated the pace caveat. The
  screen now draws its own rows (`ui/timeline_rows.py`) from the same TimelineRow and Gap the
  report prints. The report is byte for byte the same (REPORT_VERSION stays 0.41.0).
  - Timeline: the three columns are named once above each list; the tiers are said once in the
    page's note (what the document states and each record are observed; each comparison is
    derived), with how to read the times and what an Excel row is. A record reads "Mar 4, 2026,
    9:31:00 PM EST: 5 h before the stated time", its words, then its file and Excel row; a
    message's place opens it in its conversation. A call reads "Outgoing call from A to B, 2 min
    3 s" in place of "Call outgoing call from A to B, 123 s". The row's summary and notes give
    their times in the same reading words. How the date was read ("Read as ...; the end is
    exclusive.") stays in view on a flagged row and on a row whose stated time was not read in
    the one zone its records are shown in (the document states its own zone, or the phones do
    not share one); on every other row it moves into the row's "The sentence" fold. A date
    that was not compared has no such line. In a row that matches, on a link
    the document ties to the stated time itself, records further off than the tolerance (other
    calls with the same number, other messages with the same words) fold under "N more, further
    from the stated time". A record with no usable time or zone, every record of a link that
    states an order ("after", "before"), and every record of a flagged row stay in view.
    Each row has one fold, "Exported values for these N records", with each record's time as
    the report prints it, the UTC value Mabillon stores ("stored as ... UTC"), the time as the
    source printed it, its file, locator and record id.
  - Gaps: a card leads with what the file holds none of and for how long ("No WhatsApp messages
    for 4 days 10 h"), then from when to when in reading words. The phone is the heading above
    its cards. The tier and the pace caveat ("a rate, not a count of missing records") are said
    once per phone, above its cards. "Searched", with the source's coverage, stays on every
    card, in the report's own words, as do "Other phones", "No usable time" and "The document".
    "Either side" gives each record's file and Excel row (a message's opens it in its
    conversation; a call's is given without a link); the
    report's own sentence with their times and record ids, and the stored UTC values, are in the
    card's fold.
  - `core/report/timeline.py`: no output change. The sentences that state a finding are now
    public helpers both renderers call (`read_as`, `status_chip`, `compared_how`, `link_head`,
    `gap_what`, `gap_facts`, `strip_block`), so the screen cannot drift from the report on
    them. A row's summary and notes are not shared that way: the screen draws the row's own
    parts again with their times in reading words, and three fixed labels ("Records around
    it", "Records the phones hold in this time", "No quiet stretch meets the settings") are
    copies. `gap_lists` there is removed: the screen was its only caller and now draws its own
    cards; the report section never used it.
  - The time as the source printed it is in the fold, except where the line in view needs
    it: a record with no usable time leads with "Printed ...", and a record the row's note
    about a printed clock speaks of keeps ", printed ..." beside its time and is never folded.
    A record that is only near the stated time has no such note, so its printed time is in
    the fold. A phone with no zone is marked "phone zone unknown" in a row's time and in the
    page's note, as the report's own lines on these pages mark it.
  - At 760 px and under a row's parts stack; the column names are kept for screen readers and
    the records are headed "Phone records".
- Where: PR #291 (branch `claude/project-thread-4qhfdg`).
- Verified: `tests/test_screen_timeline.py` (25 tests, synthetic demo case, cloud container,
  2026-12-09 on main bbe1a89): every status, every "how far off" phrase and every link heading
  on the screen is the report's; every time, printed time, locator and record id the report
  prints for a row is on that row, with the stored UTC value beside it; the "Read as" line is on
  every row that was compared once, in view on a flagged row and on one read in another zone
  than its records; only a record known to be
  further off folds (not one with no usable time or zone, not one a printed-clock note speaks
  of, and none on a link that states an order); every card keeps its Searched line; the report section still prints its own full
  rows. The report's timeline section and its row fragment hash the same on main and on this
  branch on the demo case (2026-12-09). On the demo case at 1440 px wide the Timeline page goes from 3,782 px to
  3,414 px tall and Gaps from 3,897 px to 3,713 px; at 390 px, 7,515 to 6,439 and 6,170 to
  5,902, with no sideways scroll. Two pinned wordings
  changed with the headline: `tests/test_timeline_case01.py` and `tests/test_first_read_fixes.py`
  ("messages on" is now "messages for"). Unverified: no examiner has used the new rows.
- Open: the row's summary and notes are reworded by pattern (a time written
  "2026-03-04 21:31:00 EST" becomes "Mar 4, 2026, 9:31:00 PM EST"); a sentence core writes with
  another time format would print as the report prints it. The day strip is still the report's
  fragment.
- Affects: the review screen's wording and layout only. No capability, verdict path, model,
  privacy or network use, benchmark or customer-facing claim changes.
- Status doc: no change
