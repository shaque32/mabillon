## 2026-12-22: "About six minutes later, at 9:14 p.m." keeps its own time
- Changed: filler 29 to 30 (`_LATER`, `_times_one_act_from_another` in
  `core/audit/assumption_filler.py`).
  - A claim that times one act from another used to lose its clock time, since that time may be the
    other act's. The time is now kept when one of a closed list of phrases stands right before the
    claim's only clock time: "N seconds, minutes or hours later" (also "a few", "several", "a couple
    of", "about", "less than"), "moments later", "shortly thereafter", "soon afterward", "later that
    evening", each followed by "at".
  - The claim must write its own full date, and the phrase must open the claim or follow its one act.
    "Earlier", "at 9:14 p.m., six minutes later", two acts, two clock times and any other wording stay
    refused ("called X, calling again about 30 minutes later, at 11:00" too). So does a time so early that the act before may lie on the day before ("On June 1, 20
    minutes later, at 12:05 a.m."), since the date may be that act's.
  - No check knows the act before, so "six minutes later" stays a part only an examiner carries: the
    claim is never supported by the records alone.
- Where: local only (until the v6 tag); built on the call counts change of the same date
- Verified: tests/test_fill_later_at.py. 400 random call logs (doubled rows, unknown directions,
  missing sides and kinds): the time check passes only when a call with the number is in the time
  range, never fails, and answers the same as for the claim without the phrase. Free replay (no model
  call, cloud container, 2026-12-22) on the three public phones: 1 more claim's time is tested, no
  verdict changes, 0 false. These phones shaped the change, so this is regression evidence.
- Open: who placed the call stays unread in such a claim.
- Affects: capabilities (these claims' times are tested); no privacy or performance change; no
  customer-facing claim change.
- Status doc: pending: section 2, filler 30 "a claim's own clock time after a phrase such as 'about
  six minutes later' is read; how long after what is left to the examiner".
