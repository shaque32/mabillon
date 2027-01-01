## 2026-12-30: The citation tracer names the untrue lines it had passed, and reads a reviewed case (0.22.2)
- Changed: two hunts on 2026-12-30 showed pages with untrue lines, or with planted faults, that
  the tracer passed. It had worked some lines out by the product's own rule, took a value anywhere
  in a row for the value of its field, and accepted a known sentence anywhere. Now it:
  - works these out on its own terms: sign-offs and the time of the audit, names given after it,
    copies of one message, numbers that may be one, records with no usable time or with a date no
    phone could have, two senders in one exchange, quiet stretches, what each file says of its zone;
  - reads the days and times the document states ("9 pm.", lists of days, "about 9:41 PM", hours a
    clock change skips), numbers in words, and words with an apostrophe;
  - counts records to review once each, reads a person's own word for a link, says when two files
    share a name, and takes a conversation's own number for nobody's name;
  - holds a fixed sentence to its place and its number, and one true of some claims to those claims;
  - refuses hidden, struck-out or recoloured words, words a style sheet writes, a form about
    another claim, an answer chosen in advance, a link that goes elsewhere, and a report version
    that is not the one in the source (`page_marks.py`, new);
  - holds each stored time, sender, recipient, caller, conversation and title to the field of the
    original record that states it, and the file's hash, type, phone model, the document's pages
    and each verdict's reasons to the originals (`original_fields.py`, new);
  - reads a case an examiner has reviewed: who decided each record, what, why and when; what that
    does to each part of a claim, its verdict and the next step; verdicts confirmed or set by hand;
    and every count that changes with them (`read_decided.py`, `count_left.py`, new);
  - knows the sentence of a claim that is not tested although its records were searched, and holds
    each such sentence to its reason;
  - reads the new lines of #408, #411, #413, #416, #417, the count fix and #425.
  Beside its result it lists each table of an extraction whose columns it does not know, with its
  number of rows ("held to its row only"), so a clean trace never hides a looser check.
- Where: main (#427, merged 2027-01-01)
- Verified: 2027-01-01, cloud container, $0, no model call, stored answers, on #425 at f3d66e71
  (main b19bd892 with #425). The practice cases of the public phones, iOS 15, Android 13 and v5,
  have 0 mismatches each, with seven pasted exhibits in each; so has iOS 15 after a made-up
  examiner's review. Of 885 faults planted on the pages of the three, one at a time, 883 are caught;
  the two missed are the day named under Open. On an older head, Android 13 without a key had 0 on
  2026-12-30. No practice claim gets the new "searched" sentence, nor the line on a number in
  another form: both are read on synthetic cases, in tests/test_fidelity_not_tested.py and
  tests/test_check_statements.py.
  tests/test_fidelity_original_fields.py reads a PDF as the tracer does, with pdftotext (poppler):
  to run it, a computer needs that program. The Linux CI machines now install it.
- Open: the claim search is not on main, so the tracer does not read it here; that reader is
  written and comes with the claim search. The report's file name holds the day it is saved, which no
  record of the case gives: a later day there passes. Not read: Set up
  and run, the app's Exhibits screens, the request letter, a quoted message's context page, Audit
  log, Activity, Settings, Help. In a reviewed case a trace fails on the pages between a decision
  and the next run of the verdicts, a defense lawyer's or the AI reviewer's decisions, a flagged
  label, a decided record labeled irrelevant and a claim the second run skipped. It also fails on a
  curated report compared with a larger file. A record's deleted mark is compared with nothing, as
  no page prints it. LEAPP columns are known by name; a table that names them another way is held to
  its row only, and listed. An Excel report's places are not read. A clean trace says that what it
  reads agrees with the records, not that every line of a page is true.
- Affects: none (evaluation only)
- Status doc: applied 2027-01-01
