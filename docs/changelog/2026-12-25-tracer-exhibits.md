## 2026-12-25: The citation tracer reads the exhibits in the report (0.10.0)
- Changed: until now the tracer refused a case that holds an exhibit. It now reads the report's
  Context Restore section, the exhibits' part of the draft request, and the exhibits' quotes in the
  Selection audit (`eval/fidelity/case_exhibits.py`, `read_exhibits.py`, new). It splits each pasted
  exhibit again with code of its own, looks each part up in the case's messages, and holds every
  count, match, note and message around a match against what it finds.
  A date written with its day first ("27 July", "the 1st of May") can no longer stand among the
  words an untested claim's page says were not picked out (review of #392).
- Where: PR #000
- Verified: 2026-12-25, on #394 at 12323e4d, cloud container, $0: 0 mismatches on 1,047 pages of the three
  public development phones (v5 383, Android 13 306, iOS 15 358), each with 7 made-up exhibits
  (191 parts). The case databases are a free replay of the audit at 12323e4d. The same tracer on
  the three cases with no exhibit: 0 mismatches.
- Open: the app's own Exhibits screens (`/exhibits`, `/exhibit`, `/exhibit/match`) are not read.
  All exhibits in the runs are made up: messages of the public development phones, pasted with
  changed words, marks, names and times.
- Affects: none (evaluation only)
- Status doc: pending: in the header's "Verified on" list and in the version list, the citation
  tracer's version becomes 0.10.0, with this PR's number added after #394.
