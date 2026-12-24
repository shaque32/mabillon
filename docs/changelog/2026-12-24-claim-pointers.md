## 2026-12-24: Set up says where the document has a claim's missing date or table row
- Changed: claim proposal reads one paragraph at a time, so a claim can give a time with no date
  or cite "row 5 of Table 1". `core/claims/pointers.py` (code, no model) finds the place in the
  document, and Set up shows it under the claim until the examiner edits the wording. No date is
  ever chosen: a claim dated only by an event ("on the day of the ...") gets no date shown,
  because the nearest one can be another day.
- Where: local only (branch local/prompt-v12)
- Verified: `tests/test_claim_pointers.py` and one page test. $0 replay of the 2026-12-24 stored
  answers (development data): 61 of 412 kept claims in pass 1 and 56 of 404 in pass 2 get a
  pointer. Of the 55 distinct claims graded vague, 33 needed another paragraph and 22 of those get
  one. `make eval` not run on this branch.
- Open: not caught: an event with neither a date nor a defined name, "reported above", a weekday
  alone, a number given elsewhere. A pointer alone does not hold a claim back from "Accept all".
- Affects: capabilities
- Status doc: pending: in the claim proposal entry add "Set up shows where the document gives a
  proposed claim's missing date, table row or cited paragraph (code only; it never picks a date)."
