## 2026-12-26: Claim search: a count looks past a search that ended early (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_*.py`). A count of calls or
  messages over the days a claim names is now compared with what the files hold over all of those
  days, also when the answer's search covered fewer days or a narrower filter; one more message
  that reads as the cited ones do is named. A record that is missing from one phone's file, or that
  only stands on another day with other words, is open and no longer "differs". Right answers that
  were refused now pass: a number that is part of a name or a short code is no count, two days
  named one by one are both counted over, a time counted from a first message already told,
  "another missed call" that names nobody, "neither was picked up", "an hour and a quarter", "two
  minutes before midnight", "one second less".
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud container
  (no model run): of 968 right answers in eight practice sets 7 are refused, 16 before; of 70
  answers with a wrong part 22 pass, 26 before. In eleven older sets the same answers are refused
  as before. All were open while the change was made, so they are no measure of new wording.
- Open: a count between "after October 12 and before November 30", in "the last three days of
  March", or in "March of that year" is not compared. The claim search prompt is not signed, so no
  case uses this checker.
- Affects: capabilities
- Status doc: no change
