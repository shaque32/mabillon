## 2026-12-22: Who placed a call, when the claim names a person and no app
- Changed: filler 30 to 31 (`_caller_on_no_app` in `core/audit/assumption_filler.py`).
  - "The TARGET PHONE received a call from SUBJECT-4" had its time tested but not who placed the call,
    because a call on no named app was read only with a phone number as its other side. It now gets a
    caller row when the other side is a person the expert named, or a display name that is one account
    in the case. The row reads every app's calls, since the claim does not say which.
  - The time range then also searches only the phone the claim writes as a side.
  - No row is made when the person may hold an account nobody has linked to them: one that shows their
    name, or ends in the ten digits of an account that is theirs. Random call logs found this: without
    it, 7 of 1,200 logs failed a claim while the unlinked account held a call the claimed way.
  - Caller check 1.2.1: a call in the time range with a number no link ties to anyone, which the
    claimed caller may have placed, now holds a fail open, as it does for the time check. It may be
    the call the claim means. `tests/checks/test_sideless_calls.py` expected Contradicted there, and now
    expects it only once a link says whose number it is.
- Where: local only (until the v6 tag); built on the "minutes later" change of the same date
- Verified: tests/test_fill_caller_no_app.py. 1,200 random call logs (unknown and contradicting
  directions, missing sides, lengths and kinds, doubled rows, links to one, two or three apps): every
  pass and fail agrees with a separate reading of the raw rows. Free replay (no model call, cloud
  container, 2026-12-22): on the three public phones 2 more claims get the row and both stay
  Unproven, since calls both ways lie in the time range; 6 generated claims get it and pass. 0
  verdicts change, 0 false. These phones shaped the change, so this is regression evidence.
- Open: other wordings of the call itself ("initiated a call", "a call on Signal from X", "a call was
  placed from A to B", "a 51-second call") are still not read; nor are claims of two calls on two
  phones.
- Affects: capabilities (who placed these calls is tested); no privacy or performance change; no
  customer-facing claim change.
- Status doc: pending: section 2, filler 31 "who placed a call on no named app is read when its other
  side is a person the expert named or a display name on one account"; caller 1.2.1 "a call with a
  number nobody is linked to may hold a fail open".
