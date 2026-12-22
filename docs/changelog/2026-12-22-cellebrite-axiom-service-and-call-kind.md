## 2026-12-22: Cellebrite and AXIOM imports keep each message's service and each call's kind (#364)
- Changed: A UFDR, Cellebrite Excel or PDF, or AXIOM import now stores whether a message was an
  iMessage, SMS, MMS or RCS (`message_services`) and whether a call was voice, video or a
  voicemail (`call_kinds`), as LEAPP imports have since #289. Only a field of the record itself
  states either one; the sheet title, artifact name, model type, app and record shape are never
  read for it, and a record that does not say keeps none. Two fields that disagree store none and
  are listed for review (`service_columns_disagree`, `call_kind_columns_disagree`); a phone text
  whose `Type` or `Service` is no service Mabillon knows is listed too (`service_not_read`), as is
  a call whose value about voice or video it cannot read (`call_kind_not_read`). `Voicemail`
  beside a direction or a word saying how the call ended stores no kind. `VideoCall` False on an
  `Unspecified App Call` states no kind. A UFDR copy held twice is dropped only when both state
  the same service or neither states one; else it is imported and listed. `mabillon ufdr-check`
  (0.6.0) and the import check (1.4.0, eval only) read both fields on their own and compare them
  record by record. Versions: `ufdr` 0.5.0, Cellebrite Excel and PDF 0.5.0, AXIOM 0.4.0.
- Where: PR #364
- Verified: tests/test_service_and_kind_import.py (30: each format, batches, copies, planted
  faults both checkers must catch). The three public UFDRs (Android 12, Android 13, iOS 15)
  imported on main 18aea6c and on this change, 2026-12-22, cloud container: every message, call,
  recipient, thread and account row the same; 388 of 2,818 messages gained a service and 205 of
  454 calls a kind; `ufdr-check` 0 differences on all three. Full tests pass (14,841) and make eval
  prints what it prints on main (case01 gated 1.00, case02 0.90, case01 report-only 0.55, 0 false
  supported).
- Open: Two gaps in core/audit/checks/_common.py (Claude review on #364) must close on main before
  this merges, because a check could pass where today it holds open: a message with no stored
  service on an app such as Textra is ruled out of a service once its source stores any service
  (true of LEAPP, which files phone texts under one app, not of these imports), and a stored `Mms`
  is ruled out of RCS. No absence passes on these imports today (none counts as a full
  extraction), but an "exactly N" count check could. The scored import check's run 3 (commit
  45ffb96) does not cover this importer code; a new blind check of UFDR, Excel and AXIOM is owed
  after merge, and pilot use of those formats waits for it. The AXIOM field names `Service`,
  `Message Service` and `Video Call`, and the Excel column `Video call`, are assumed: no real
  export or public column list naming them was found, so a real one may store none. The checks
  count a stored `Sms` toward a claim about SMS only as a maybe, on Android too (the raw word is
  the one iOS uses loosely). Android 13 writes 72 one-recipient texts with no attachment as `Mms`;
  they are stored as stated, though they may be RCS (a guess). An Android phone's own calls state
  no kind. Cases imported before this change keep no service or kind until re-imported.
- Affects: capabilities (a claim naming iMessage, SMS or a kind of call can be checked on these
  imports by the checks already on main); privacy, performance and customer-facing claims none.
- Status doc: pending: Versions, Importers: `ufdr` 0.5.0, Cellebrite Excel and PDF 0.5.0, AXIOM
  0.4.0 (message services and call kinds where the export states them, this PR); import check
  1.4.0 and `ufdr-check` 0.6.0. Known limits, item 3: replace "Native Messages records from UFDR
  and Cellebrite imports do not say whether a message is an iMessage or an SMS (iLEAPP imports
  store the service since `leapp` 0.4.0, #289)" with "Native Messages holds iMessage and SMS
  together; imports store each message's service where the export states it (`leapp` since 0.4.0,
  #289; UFDR, Cellebrite and AXIOM since this PR, AXIOM's field names unverified on a real
  export)".
