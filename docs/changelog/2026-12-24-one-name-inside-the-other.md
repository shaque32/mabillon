## 2026-12-24: A name that is part of the other never tells two accounts apart
- Changed: the same-account check (1.0.4) failed when each of two names found one account and the
  accounts differed. It now stays open when one name stands whole inside the other, as in a group
  title that lists its members (between spaces, commas, semicolons, slashes or brackets). The records then use the same words for both. An app can store one
  account under two ids, and with the name missing on one row the check called one account two.
- Where: branch, not merged
- Verified: `tests/checks/test_unit.py`. Two names of every account on three development phones, one
  stored name, contact or title taken out at a time (314 tries, 2026-12-24): 4 wrong fails before,
  0 after. The 181 signed claims of synthetic case01 and case03 to case06 are unchanged.
- Open: two accounts under two names that share no words, where one is really the other, still fail.
- Affects: capabilities (fewer wrong Contradicted). No signed verdict moves.
- Status doc: pending: same_account 1.0.3 becomes 1.0.4 (a name that is part of the other holds it
  open).
