## 2026-12-26: Claim search: a detail is refused only when it is read with certainty (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_*.py`) refused right answers over
  details it had misread. A length in seconds now differs by any other number of seconds; "six
  seconds longer" compares two calls; "8:16 in the evening" is not 8:16 a.m. when a part is called
  differs; a gap may stand between any two cited records it can mean, and one the message tells
  itself is not measured; a message known by its code or its words can differ in its day; a quoted
  bare phrase ("that drop") is no statement to be denied; a report cut over several parts is read
  with the parts before it; a time in a zone the claim names counts for a quoted message; "a second
  number" no longer asks for two numbers. New: a group the claim calls by another title than the
  source does, and a call "over in 54 seconds", are now checked.
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud container
  (no model run): of 402 right answers to newly worded claims 28 are
  refused, 52 before; of 426 older ones 2, 5 before; of 300 made-up wrong answers 21 pass, 21
  before. These answers were open while the change was made, so they are no measure of new wording.
- Open: a gap or a figure that a claim turns about inside one message ("at 92%, down from 45%") is
  not caught. The claim search prompt is not signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
