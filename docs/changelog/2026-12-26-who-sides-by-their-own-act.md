## 2026-12-26: Claim search: a side is read only from the message or call itself (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_who.py`) took a name for a sender
  or a receiver from words that tell of something else: what a text says or whom it addresses, the
  participle of an item ("in a message sent at 9:15"), a verb with no message or call as its object
  ("was getting close"), a link's target, a sum of money, a place that was "exchanged". Those give
  nobody a side now, and an unknown name has none where the same act already has a known one there. A
  record that leaves the other side blank may stand beside the one that shows who. Now refused: a
  part that gives only the time of an act but cites somebody else's record, a named group whose
  cited messages stand in a group of another title, and a wrong sender named after a quote or a
  length ("received a call of 154 seconds from").
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud
  container (no model run): of 402 right answers not used before, 38 are refused, 52 before; of 300
  made-up wrong answers 22 pass, 21 before.
- Open: other checks still refuse right answers. The claim search prompt is not signed, so no case
  uses this checker.
- Affects: capabilities
- Status doc: no change
