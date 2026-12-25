## 2026-12-25: The citation tracer reads labelled names, a zone set aside and bare second counts (0.5.1) (#388)
- Changed: three of the changes merged together print something tracer 0.5.0 (#376) did not know,
  and it stops on what it does not know. #380 keeps a name that says guilty, innocent, leader or
  deleted out of Mabillon's sentences: they say "[account name 1]", and a list under them gives the
  name and its records. The tracer holds each list to the case (the name, what kind of value it is,
  its first records and their number, one label a name, no label unused), then reads the name where
  its label stands (`eval/fidelity/listed_names.py`, new). A list wrong in anything stays on the
  page and fails the run. #336 says in Limitations that a zone the expert gave was set aside when
  the import finds that the phone changed zone; the tracer holds who, when, which phone and which
  zone to the audit log, and reads the timeline's notes on a phone with no zone and on one that
  changed zone. #369 writes "(UTC epoch seconds)" beside a printed time that is a bare count of
  seconds; the tracer expects it beside such a count that gives the record's own time, and
  nowhere else.
- Where: PR #388
- Verified: free replays of the three public development cases, imported again on #388's 9e587309
  with this change, $0, cloud container, 2026-12-25: 0 mismatches on their 1,408 pages (v5 448,
  Android 13 416, iOS 15 544), and 0 on 769 pages of the same Android 13 and iOS 15 phones with
  people named "Deleted Account" and "Team Leader". 141 wrong versions of the seconds note planted
  on v5's pages (left out, or reworded), all caught. 434 wrong lists and labels planted earlier on
  #380's 68d40b97, all caught; 15 of 15 wrong versions of #336's two sentences caught on a
  synthetic phone.
- Open: a phone that changed zone is in no public case. On a synthetic one the tracer reads the
  zone set aside, but not the import's lines on the zones it found, so it would stop on them.
  Three things #380 can print are not known to the tracer, so it would stop on them: the notice in
  place of an AI reviewer's reason, a claim named as not shown, and a list with a name of a record
  that a bundle leaves out.
- Affects: none (evaluation only)
- Status doc: pending: in the header's "Verified on" list and in the version list, "citation tracer
  0.5.0" becomes "citation tracer 0.5.1", with #388 added after #376.
