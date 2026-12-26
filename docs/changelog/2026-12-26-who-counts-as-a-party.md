## 2026-12-26: Claim search: only a certain party is checked for its side (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_who.py`) refused right answers
  because it read codes, order numbers, places, topics, roles and product names as a sender or a
  receiver. It now checks a side only for a name or number that the case or the files tie to an
  account, a number or account written as one, or a proper name that is itself the subject or the
  object of the sending, calling or writing, and only where the wording says which side. Dropped:
  the check of names in the reason, the refusal of roles ("the supplier"), and the rule that all
  parts of a clause cite one record. A word of the document's own needs explaining in one part's
  reason only.
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud
  container (no model run): of 426 right answers to newly worded claims 87 are refused, 138
  before; of 300 made-up wrong answers 11 pass, 4 before.
- Open: a role shown without support ("her aunt texted") is no longer refused here. The claim
  search prompt is not signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
