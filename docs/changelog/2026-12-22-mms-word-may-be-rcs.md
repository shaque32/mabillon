## 2026-12-22: A source's "Mms" may be RCS, and only LEAPP output tells a phone's services apart
- Changed: `core/audit/checks/_common.py`, read by five checks and the alternatives. Android keeps
  some RCS chats in its MMS store, and an export may call them "Mms". Three readings change:
  - A message whose source calls it "Mms" is not certain to be MMS: it may be one of a claim on
    MMS, SMS or RCS and holds such a check open, never counted or ruled out. A table of MMS only
    (ALEAPP's, which gives no word) still makes its rows MMS for certain.
  - "This source tells the phone's services apart" is now said of LEAPP output only. A Cellebrite
    or AXIOM import keeps the source app's name, so an app such as Textra may hold any service.
  - A message on an app called "SMS" (or "iMessage") counts under that app's name only when its
    stored service is one the name can mean. An AXIOM export files iMessages under "SMS" too: such
    a row holds a claim of an SMS open and never proves or fails it.

  Versions: absence 1.3.1 to 1.3.2, count 1.6.1 to 1.6.2, sender 1.4.1 to 1.4.2, time 1.6.1 to
  1.6.2, weekday 1.2.1 to 1.2.2, alternatives 1.2.1 to 1.2.2. Must merge before import PR #364,
  which starts storing services from other formats.
- Where: local only (until the v6 tag)
- Verified: tests/checks/test_services_and_call_kinds.py and the version pins. Free replay of stored
  filler answers (no model call, cloud container, 2026-12-22) on 663 claims against main: 0 moves,
  and 0 on the v5 phones re-read with their message services stored. No message there carries the
  word "Mms", so the change costs no decided claim.
- Open: no phone at hand has an "Mms" word from a source, and none an app
  called "SMS" with an iMessage on it, so both holds are tested on invented rows.
- Affects: capabilities (a service claim stays open on more sources); no privacy, performance or
  customer-facing claim change.
- Status doc: pending: section 2 and 4, versions absence 1.3.2, count 1.6.2, sender 1.4.2, time 1.6.2,
  weekday 1.2.2, alternatives 1.2.2, each "a source's 'Mms' may be RCS, and only LEAPP output tells
  the phone's services apart".
