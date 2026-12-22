## 2026-12-22: Calls counted by who placed them and by kind
- Changed: filler 28 to 29 (`core/audit/call_tally.py`, new, and `_call_tally` in
  `core/audit/assumption_filler.py`), absence 1.3.2 to 1.3.3, count 1.6.2 to 1.6.3.
  - The filler reads a claim that counts calls by side or kind ("three calls with X: two outgoing
    and one incoming", "two FaceTime video calls with X"), or says one side placed none ("logged no
    calls from X"). It sets `called_by` and `call_kinds` of contracts 0.10.0, which nothing filled
    before. One row counts all the calls and one row each part; the parts must add up.
  - The list of wordings is closed. The whole sentence must be one of the forms, so "only", "about",
    "missed", "at least", a second clause, two apps, a side or an app the case does not know leave
    the claim untested, as before. It runs only when the model's answer left no count or absence;
    the model's other rows are then dropped, except a person's identity. Two days ("on June 1 and
    June 4") are no range and are not read.
  - Absence and count now say who placed a call only when the stored direction agrees with the
    stored sides, as the caller check does. A call of unknown direction, or one marked incoming but
    stored as from the phone's own account (2 Wickr calls on the Android 13 phone), holds the claim
    open. A call whose kind the source did not store does too. Found by random call logs before
    release: without it such a call decided the claim.
- Where: local only (until the v6 tag); built on the "Mms" change of the same date
- Verified: tests/test_call_tally.py, tests/test_fill_absence.py, tests/checks. 500 random call logs, 3 absences and 1 split
  count each: every pass and fail agrees with the calls stored. Free replay (no model call, cloud
  container, 2026-12-22) on 663 claims against main: 2 more claims decided, both Contradicted as
  their keys say; 0 decided claims change, 0 false supported or contradicted. 6 more counts are now
  tested and stay unproven. These phones shaped the change, so the numbers are regression evidence.
- Open: "missed", "answered" and "voicemail" calls, calls on two apps together, and a side named only
  as someone's number are not read. An exact count never makes a claim supported by code (rule 3c'),
  so a correct count waits for the examiner.
- Affects: capabilities (call counts and absences by side and kind are tested); no privacy or
  performance change; no customer-facing claim change.
- Status doc: pending: section 2 and 4, filler 29 "a count of calls by who placed them or by kind,
  and an absence of calls one side placed, read from a closed list of sentences"; absence 1.3.3 and
  count 1.6.3 "a call whose direction does not bear out its sides does not say who placed it".
