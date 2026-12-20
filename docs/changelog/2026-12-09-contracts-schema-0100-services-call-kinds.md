## 2026-12-09: contracts and schema 0.10.0: message services, call sides and call kinds (#289)
- Changed: `core/contracts.py` and `core/schema.sql` 0.9.0 -> 0.10.0, applied verbatim as Arsh
  signed them 2026-12-09 03:31Z ("Approve all three" on the decision card in the v5 accuracy
  thread; diffs in PROPOSED_CHANGES.md). New: `MessageService` (imessage, sms, mms, rcs),
  `CallKind` (voice, video, voicemail), `Message.service`, and `AssumptionParams.called_by` and
  `call_kinds`; side tables `message_services` and `call_kinds` (no row = the source did not
  say). Every assumption id changes once (ids hash all params). Code using them:
  - LEAPP importer 0.4.0 stores iLEAPP `Service` (iMessage, SMS, RCS), ALEAPP SMS = sms and
    MMS = mms, iLEAPP `Call Type` (Phone Call and FaceTime Audio = voice, FaceTime Video =
    video) and ALEAPP raw call type 4 = voicemail, with the raw value. An unknown iLEAPP
    service is flagged `service_not_read`. A case made before 0.10.0 gets the side
    tables when an audit runs, verdicts are re-decided, or an import writes service or kind
    rows; until then its messages and calls read as of no stated service or kind, and the
    export preview counts the missing tables as empty.
  - Checks: count 1.5.0, absence 1.2.0, sender 1.3.0, time 1.3.0. A channel naming a service
    ('imessage', 'sms') admits a message stored as that service on a phone's own messages app.
    A message with no stored service, or a call with no stored kind, never counts toward a
    stated one: it holds an exact or at-most count and an absence open, blocks a sender pass
    and blocks a time fail. Counts and call-only absences filter calls by `called_by` and
    `call_kinds`.
  - Filler 20 (19 on main is #300's): a claim that writes only "iMessage" or only "SMS" reads, on an app holding
    both (iOS "Native Messages"), the service the case stores there, with no expert-only event
    for the word; a count or an absence then reads that service alone. "Texted", "a text
    message", or a service the case does not store keep the old reading.
  - Around the checks: retrieval 0.3.0 searches every phone messages app for a service
    channel, so the labeler sees the records the checks read; a source that read "Native
    Messages" in full counts as reading its services in full (absence and exact counts on
    LEAPP); the "another app" alternative 1.1.0 never lists a message of unknown service as
    outside the service named, and says "other services, apps or calls" (Claude review). A
    handle on a service channel resolves on the app holding it ("Native Messages"), and a
    one-party time check keeps an incomplete copy of unknown service from anyone as possible.
    An absence whose claim quotes words ('no "urgent" iMessages') is refused, for any
    absence code reads the sides of and for any absence on a service, since the quoted words
    were read as blank (CodeRabbit). An app named for a service ("SMS", "iMessage"; an AXIOM
    "SMS" app holds MMS too) is read as that service only for a message stored as it, and as
    the app only when a channel names it as the app. A count reads a copy that may be on the
    service beside the rows it counts, so one message stored three times holds "exactly" open.
    "Three iMessages" is a count; "as well as throughout the following month" is a second
    period (CodeRabbit round 2). An absence on a service whose sides the model gave, also
    one code puts on the service when no app was given, reads only plain contact words: a
    quote or a topic ("no iMessages about the car") is refused, as the app holding both
    services refused it before. A service's coverage counts its stored rows by source, copies
    left out (Claude review).
  - Case removal and the reproducibility bundle carry the side rows.
  - Grok review on `00a81bf`: the rows digest (`pipeline._cited`) binds a cited message's
    stored service and a cited call's stored kind, so a side row changed after a verdict is
    caught by `changed_rows`, the export gate and `verify`; a record with none keeps the
    digest it had (no case on main has side rows, so no re-run is needed). The report and the
    review screen show the stored service or kind beside each cited record. An iOS "SMS" row
    (iLEAPP's word, which iOS writes for an MMS too; raw kept) is never counted as SMS for
    certain: under 'sms' it holds an exact or at-most count and an absence open, never fails
    one, and blocks a sender pass; an SMS from ALEAPP's SMS table (raw NULL) still counts. A
    message with no stored service holds a service count or absence open when its app reads
    like a phone's own messages ("Messages", "Text Messages", "unknown", "...MobileSMS"), or
    is any app but a known third-party one on a source that stores no services. Weekday
    1.1.0 reads such a message too, so one pointing to another day holds it open; 1.1.1 never
    passes on such messages alone (Grok round 2). Report 0.45.0 (0.43.0 and 0.44.0 on main
    are #299's and #300's) prints the stored service or kind. same_account 1.0.2 records the
    service channel reading ("Native Messages" accounts found under 'imessage'), and holds
    open, never fails, when the handles resolve on two apps that may hold the service (one
    line can sit on both).
    Service channels are matched as written: lower-case 'sms' is the service, "SMS" the app
    (tested). ALEAPP voicemail (type 4) rows have no sides, so a call count that names a side
    never counts them (fail closed).
  - The import row digest (`core/ingest/rows_digest.py`, #299) also binds `message_services`
    and `call_kinds` per source, so verify-bundle fails a side row edited after import; a case
    made before the side tables logs no digest for them (verify notes it).
- Where: PR #289 (branch `claude/project-thread-p2sp0n`), synced with main `d44fd02`
  (2026-12-20).
- Verified: free replay of stored v5 filler answers and labels (no model call, $0, cloud
  container Linux x86_64, 2026-12-09) on a v5 case db with side rows filled from the public
  phones' LEAPP output: correct 61 -> 65 of 150 with labels and 63 -> 66 without, against main
  `39e3fa8`; this PR's own share over #285 + #287 + #288 is +1 (V096 UNPROVEN -> CONTRADICTED,
  gold CONTRADICTED). 0 false Supported and 0 false Contradicted. Re-run 2026-12-15 after the
  Grok fixes: unchanged (66 / 65, 0 false either way). Android 13 and iOS 15 dev
  phones (UFDR, no side rows) unchanged. New tests in `tests/test_leapp.py`,
  `tests/checks/test_services_and_call_kinds.py`, `tests/test_assumption_filler.py` and
  `tests/test_fill_absence.py`. Eval and CI: see the PR body.
- Open: nothing fills `called_by` or `call_kinds` yet (v5's one-side and one-kind call counts
  have no party, which the count check does not make, and "missed" is no call kind); a
  follow-up pairs that fill with party-less call counts. UFDR and Cellebrite reports keep no
  services or kinds yet. Alternatives (`core/hypotheses/explain.py`) still list copies,
  same-people rows and clock offsets by `channel_ok` only (explanation text, no verdict). v5 is
  development data (its key shaped these fixes); v6 measures
  them. Synthetic and public data, not real-case validation.
- Affects: capabilities (iMessage and SMS claims on iOS read the stored service; counts and
  absences can be held open by messages of unknown service); privacy no change; performance no
  change; customer-facing claims no change.
- Status doc: pending: header "Contracts and schema" line: 0.10.0 on main (add "0.9.0 LEAPP
  source kind #264, 0.10.0 message services, call sides and kinds #289"). "Importers
  (main)" line: add "iLEAPP and ALEAPP `leapp` 0.4.0 (`core/ingest/leapp.py`; message
  services and call kinds since 0.4.0)". "Other versions (main)" line: count 1.5.0, absence
  1.2.0, sender 1.3.0, time 1.3.0, weekday 1.1.1, same_account 1.0.2,
  report 0.45.0, assumption filler 20, retriever 0.3.0, alternatives
  (`core/hypotheses/explain.py`) 1.1.0. Pipeline table row 5: add "A claim
  writing only "iMessage" or only "SMS" reads that stored service on an app holding both
  (filler 20, schema 0.10.0)." These versions supersede the count 1.4.0, absence 1.1.0 and
  filler 18 that the call-only entry (2026-12-09-call-only-absences-and-counts.md, #287)
  pends: when both are applied, apply that entry first and this one last.
