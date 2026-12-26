## 2026-12-26: Claim search: a part that its own cited message contradicts is refused again (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_against.py`, `claim_said.py`,
  `claim_content.py`) now refuses a part it marks shown when the cited message plainly says
  otherwise: another code ("419-081" of "419-018"), another number of the same unit ("20 minutes"
  of "30 mins"), another day of the month, another app, the same act denied with a verb that means
  the same ("had received" of "didn't get that one") or by a bare no to the question, and an act
  the message tells of a third person whom the claim does not name. It no longer refuses a denial of
  something else ("i dont want the red bike, the blue one is good"), up to a time, or by somebody
  else; a heading before a question; "two prices" followed by them; a figure with a thousands mark;
  the day of what is to come; an answer told after a quote ("to which QUILL responded that ...").
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud container
  (no model run): of 70 wrong answers a hurried reader would give 19 pass, 26 before; of 140 newly
  worded right ones 9 are refused, 15 before; the older right answers and the 300 made-up wrong
  ones are unchanged. All of these were open while the change was made, so they are no measure of
  new wording.
- Open: a past denial that the same message then lifts ("couldnt find it all day, then ...") is
  still refused; a lower-case name no phone has saved is read only where the message starts with it.
  The claim search prompt is not signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
