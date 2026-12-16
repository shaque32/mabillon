## 2026-12-16: Citation tracer 0.2.0 reads the screen's Timeline rows and call rows
- Changed: the fidelity tracer (eval/fidelity/trace_citations.py, 0.1.0 -> 0.2.0) missed
  displays added by the screen's Timeline rows (#291): each row's record line (its local time
  read out, the time as printed, a call's length in reading words such as "1 min 36 s", its
  parties, a message's words, and the place in its file) and the "Exported values" fold (local
  time, stored UTC, printed raw, record id) were read by no check, so about 200 local times per
  case went unchecked, and call lines with a length over a minute showed as untraced. Found by
  the tracer re-run after #300. New: tl_rows() checks each Timeline row against the original
  row of the record its place names (and that the place shown is the record's own); a pattern
  for the Exported values fold; a call row in a claim page's record table is checked by its
  locator (it opens no conversation, so it was skipped); a call's length must be its record's;
  a time column holding epoch seconds before 2000 reads as such (v5 GroupMe row 146 holds
  64092211, shown faithfully as 1972-01-12 19:23:31 UTC, which the tracer had called wrong).
  Grok round 1 (2 blocking, fixed): Timeline rows of a record with no usable time ("Printed
  <raw>") or of a phone with no known zone (UTC, "(phone zone unknown)") are read too, and a
  screen Timeline record line no pattern reads is now a mismatch; a record-table call row whose
  locator two phones share must match one of their records, and a row whose place names its
  file is read in that file (a place no check reads is a mismatch). A call's shown length is
  also read against its original row, not only its stored value (the independent re-run: a
  call no claim cites gets no field check). A time column named for a zone or a length is
  never read as epoch seconds. A call bubble is read against the rows at its second that hold
  its length (else a call table's): a chat app's message row for the same call, with the
  other direction, no longer lets a flipped call direction pass (A13 claim D013, found by
  the new planted faults). A printed raw value must be the cell its record's time was read
  from, not any cell of the row (a read time a second later passed, v5 V121), and an app
  name on an evidence card is read against the app stored for its record, not only against
  other cards (a table shown on one card had none to disagree with, v5 V136).
  Grok round 2 (1 blocking, fixed): a record-table row whose cell names no file is read on
  the phone the note above its table names, never on whichever phone fits best; with no file
  named and two phones at the locator it is a mismatch. Also fail closed: an app card is read
  against its own phone's stored app; a printed value for a record that stores none; a call
  bubble whose call row cannot be told from a message row of the other direction; a
  record-table row with an empty place that shows a time; a Timeline line in a lead form no
  pattern knows (it still shows a time or a compare mark) counts as unread.
  The fault planter (eval/fidelity/plant_faults.py) now runs the tracer's own page-check list
  (Tracer.check_page), so a new check is planted against too; before, it missed the Timeline.
  New planted faults: a Timeline call's length, place, number and printed time.
  Test and validation code only: no product code, display or verdict changes.
- Where: branch claude/project-thread-burnig (PR #320)
- Verified: tests/test_fidelity_tracer.py (56; the 26 new ones, 20 of which fail on the
  round-0 tracer, build Timeline rows with ui.timeline_rows.compared_line). Free replays on main 80548fd (has #300) of
  v5 two-phone LEAPP, Hickman Android 13 UFDR and iOS 15 UFDR ($0, no model calls, cloud
  container, 2026-12-16): 0 wrong times, 0 wrong values, 0 records without their row, 0 cut
  spans; Timeline rows checked 290 / 175 / 207; planted faults (11 kinds, 25 each) 275 of
  275 caught on v5 and on Android 13 (with 0.1.0 the planter missed 1 and 3 of 175, all
  Timeline or call-table times; before the round 1 fixes it missed 3 on v5 and 2 on Android
  13).
- Open: Mabillon's own words still sit inside cited spans (composed); a markup change that
  cites only the source's words is a later PR. LEAPP MMS bodies trimmed at their ends (96 on
  v5) belong to the ingestion validation.
- Affects: no capability, privacy, performance or customer-facing claim; the fidelity
  validation's measure only.
- Status doc: no change
