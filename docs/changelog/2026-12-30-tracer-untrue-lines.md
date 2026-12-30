## 2026-12-30: The citation tracer names the untrue lines it had passed (0.12.1)
- Changed: two hunts on 2026-12-30 showed pages with untrue lines, or with planted faults, that
  the tracer passed. It had worked some lines out by the product's own rule, took a value anywhere
  in a row for the value of its field, and accepted a known sentence anywhere. Now it:
  - works these out on its own terms: sign-offs and the time of the audit, names given after it,
    copies of one message, records with no usable time or with a date no phone could have, two
    senders in one exchange, quiet stretches, the days and times the document states (lists of
    days, "9 pm.", hours a clock change skips), what each file of a phone says of its zone;
  - counts records to review once each, reads a person's own word for a link, and says when two
    files share a name (`case_log.py`, new);
  - holds a fixed sentence to its place and its number, and a sentence true of some claims to
    those claims (`page_floor.py`);
  - refuses hidden, struck-out or recoloured words, words a style sheet writes, a form about
    another claim, an answer chosen in advance, a link that goes elsewhere, and a report version
    that is not the one in the source (`page_marks.py`, new);
  - holds each stored time, sender, recipient, caller, conversation and title to the field of the
    original record that states it, and the file's hash, type, phone model, the document's pages
    and each verdict's reasons to the originals (`original_fields.py`, new);
  - refuses "Every model step runs on this computer" on a case whose questions were sent out.
  And it lists, beside its result, each table of an extraction whose columns it does not know, with
  its number of rows ("held to its row only"), so a clean trace never hides a looser check.
- Where: local only
- Verified: 2026-12-30, cloud container, $0, no model call, on 9ef15870 (#401) with this change: 781 tests
  of the tracer, its counts and the changelog pass. 88 of them are new and plant the faults. The 14
  recheck faults stored in a copy of the Android 13 case: 13 named, the other is the deleted mark
  below. The four practice cases of the public phones, seven exhibits in each, redrawn as cloud
  cases: only the faults listed under Open (Android 13, drawn with no key, 376; iOS 15 168; v5 268
  and 268). Every stored message and call of the three phone sets, 7,676 records, agrees with its
  named fields.
- Open: these faults stay in the product until their own fixes land, and a trace names each one:
  "local AI reviewer" on a cloud case; "Mabillon found N records" counting one record twice; the
  people of a chat shown as its title; quiet stretches hidden by a message dated 1972; "Every
  model step runs on this computer" on a cloud case opened with no key. A record's deleted mark is
  compared with nothing, as no page prints it. LEAPP columns are known by name, so a table that
  names them another way is held to its row only, and listed; the practice cases have none. Still not read: Set up and run, the app's
  Exhibits screens, the request letter, a quoted message's context page, Audit log, Activity,
  Settings, Help, a reviewed case.
- Affects: none (evaluation only)
- Status doc: pending: in the version list, the citation tracer's version becomes 0.12.1.
