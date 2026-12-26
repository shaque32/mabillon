## 2026-12-26: Claim search: claims written as notes, tables and exhibit lists (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_answer.py`,
  `claim_content.py`, `claim_counts.py`, `claim_days.py`, `claim_gaps.py`, `claim_reach.py`,
  `claim_who.py`). It refused some right answers because it misread clipped wording. Now: the
  number of a heading or a list entry, and a claim's own count of what it lists, are no figure of a
  message; "mm:ss" is a call's length, or a gap before "later", before it is a time of day;
  "09:49" is a.m.; "22 to 24 March" and "each day" of two named days are read; a label of four
  digits or a handle says whom a count is with; a day that a message tells of is not its own day;
  "QUILL > ADEYEMI" and "QUILL to ADEYEMI" at the start of a note say who to whom, when the case
  ties both names, so the other way round is now refused.
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Right answers rewritten as notes (478 in five sets, no
  model run, a cloud container, 2026-12-26): the share refused at first sight fell from 11 of 101
  (the first set, before any change) to 5 of 100 (the fifth); some of those rewrites were
  themselves unsound. Of 57 with one detail made wrong, 13 pass, 14 before. No stored right answer
  that passed is refused, and no older made-up attack passes more than before.
- Open: 13 of those 57 pass, mostly a wrong total in a clipped count and a wrong way in a table
  row. The rewrites are by the author of the change, not by an outside party. The claim search
  prompt is not signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
