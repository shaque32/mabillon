## 2026-12-22: "No contact of any kind" can be contradicted
- Changed: filler 31 to 32 (`core/audit/no_contact.py`, new, and `_no_contact_of_any_kind` in
  `core/audit/assumption_filler.py`). The absence check is unchanged.
  - "The TARGET PHONE had no communication of any kind with X in October 2022" was left untested. It is
    now read when the whole sentence is one of a closed list: "had no contact with", "there was no
    contact between", "did not communicate with", "X's records show no contact with", "the extraction
    holds no Skype communication between", each with or without "of any kind", "whatsoever", "at
    all", "in any form" or "by any means".
  - One phone, or its one owner on the case's only phone, and one other party: a person, a number, or a
    display name that is one account on the app the claim names. The time is one day, one range, or a
    whole month or year with its year written.
  - Code alone never supports such a claim. A core event no check reads stands beside the absence, so a
    record between the two sides contradicts the claim and finding none waits for an examiner.
- Where: local only (until the v6 tag); built on the "caller on no app" change of the same date
- Verified: tests/test_fill_no_contact.py, tests/test_fill_absence.py. 600 random logs of calls and
  texts (missing sides, senders, receivers and times, doubled rows): the check fails exactly when a
  record names both sides in the time stated, and passes only when none does or may. Free replay (no
  model call, cloud container, 2026-12-22) on 663 claims: 2 more claims decided, both Contradicted as
  their keys say; 1 more tested and still Unproven; 0 decided claims change, 0 false. These phones
  shaped the change, so this is regression evidence.
- Open: "only by WhatsApp", "no calls of any kind" on a whole phone, and "with anyone" are not read;
  the last two wait for contracts 0.11.0 and policy P3.
- Affects: capabilities (these absences can be contradicted); no privacy or performance change; no
  customer-facing claim change.
- Status doc: pending: section 2, filler 32 "no contact of any kind between a phone and one other party
  is read from a closed list of sentences; a record contradicts it, finding none leaves it unproven".
