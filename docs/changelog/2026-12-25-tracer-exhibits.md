## 2026-12-25: The citation tracer reads the exhibits in the report (0.10.0)
- Changed: until now the tracer refused a case that holds an exhibit. It now reads the report's
  Context Restore section, the exhibits' part of the draft request, and the exhibits' quotes in the
  Selection audit (`eval/fidelity/case_exhibits.py`, `read_exhibits.py`, new). It splits each pasted
  exhibit again with code of its own, looks each part up in the case's messages, and holds every
  count, match, note and message around a match against what it finds.
  A date written with its day first ("27 July", "the 1st of May") can no longer stand among the
  words an untested claim's page says were not picked out (review of #392).
- Where: PR #400
- Verified: 2026-12-30, on main 6edff364 joined with #402, #404 and #405, cloud container, $0: 0
  mismatches on 960 pages of the three public development phones (v5 312, Android 13 297, iOS 15
  351), each with 7 made-up exhibits (191 parts), and on v5 again with an answer to the phone-zone
  question and 7 other exhibits (312 pages, 70 parts). The case databases are free replays of the
  audit on that code. The last review of this code found 10 gaps. Two let a wrong page pass: a
  part dropped or changed after the paste, and an exhibit's line missing from the Selection audit
  or printed twice. Seven stopped the reader or failed a right page. Those nine are fixed, each with
  a test in `tests/test_fidelity_exhibits.py`. The tenth is the first item under Open.
  A later review found one more: a wrong count of what the document quotes passed when it stood in
  an exhibit's part of the Selection audit, which the count checks do not read. Such a sentence is
  now a fault there; with that change, v5 and iOS 15 with their exhibits (2026-12-30) give no new
  mismatch.
- Open: a match between Cyrillic and Latin spelling is not looked up again, so a case that has one
  fails the trace even when its page is right. The app's own Exhibits screens (`/exhibits`,
  `/exhibit`, `/exhibit/match`) are not read. All exhibits in the runs are made up: messages of the
  public development phones, pasted with changed words, marks, names and times.
- Affects: none (evaluation only)
- Status doc: pending: in the header's "Verified on" list and in the version list, the citation
  tracer's version becomes 0.10.0, with this PR's number added after #405.
