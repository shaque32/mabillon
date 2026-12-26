## 2026-12-26: Claim search: codes of another service, questions told as statements, listed counts (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_against.py`, `claim_said.py`,
  `claim_content.py`, `claim_quotes.py`, `claim_answer.py`) now refuses a part it marks shown when
  every cited message gives the code of another service than the claim names; when a whole question
  ("u still need it?", "you were on wifi, right?") is quoted as a statement and the claim does not
  say that it was asked; when "not yet" or "no" answers the very act the claim reports as done of
  "him" or "it"; when "didn't get it" is told as "had reached him"; and when "nadia has it" is told
  as "he had it himself". It refuses a part marked differs that is only a code the message gives
  with a hyphen. It no longer refuses a quote after "had to"; a number word that counts what the
  claim then lists; an hour the message names beside its own time of sending; nor a differs where
  the "not" stands before another word than in the message.
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud container
  (no model run): of 80 wrong answers a hurried reader would give 12 pass, 19 before; of 140 newly
  worded right ones 12 are refused, 16 before; the older right answers and the 300 made-up wrong
  ones are unchanged. All of these were open while the change was made, so they are no measure of
  new wording.
- Open: "the second parcel had reached her" of "didn't get the second parcel" passes. The claim
  search prompt is not signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
