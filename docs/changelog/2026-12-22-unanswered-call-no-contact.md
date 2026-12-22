## 2026-12-22: A missed call alone does not contradict "no contact"
- Changed: absence check 1.3.3 to 1.4.0 (`_unanswered` in `core/audit/checks/absence.py`). For a claim of
  no contact or no communication, a call logged missed or as voicemail, or stored with no length or a
  length of 0, no longer contradicts the claim by itself. The check stays open and names the calls for
  the examiner. Before, one such call turned the claim Contradicted with no one asked, although a
  call nobody answered is not plainly communication.
  - A message, or a call stored with a length above 0, contradicts such a claim as before, and the
    unanswered calls are shown beside it.
  - A claim about calls ("never called", "logged no calls from") still fails on an unanswered call.
- Where: local only (until the v6 tag); built on the "caller on no app" change of the same date
- Verified: tests/checks/test_unanswered_contact.py. 600 random logs of calls and texts (missed, 0 s
  and unknown-length calls, missing sides and times, doubled rows): the check fails exactly when a
  message or a call with a length names both sides in the time stated; the version before got 80 of
  the 600 wrong by that reading. Free replay (no model call, cloud container, 2026-12-22) on 663
  claims: 0 moves, 0 false.
- Open: a missed call logged with a length (a ring, or a voicemail left) is held too. "Did not call or
  text X" names no app, so it is read as no contact and a missed call holds it open.
- Affects: verdict paths (fewer Contradicted on absences, never more); no privacy or performance
  change; no customer-facing claim change.
- Status doc: pending: section 2, absence check 1.4.0 "a call not shown answered holds a claim of no
  contact open instead of contradicting it".
