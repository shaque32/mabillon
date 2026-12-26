## 2026-12-26: Claim search: a detail of the record next door is refused (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_*.py`). When a claim tells of one
  call or message, its length or its quoted words no longer pass on another record than the one
  cited for the call or message itself. A count "between" two sides looks past a search that kept
  to one direction, and a count over a named month past one that ended early. A number written with
  and without "+" is one number; a quote that the next message of the chat holds, and a second
  message or call whose own record is missing, no longer "differ". The number a message came to is
  open where the record leaves its receiver blank. "Exactly" allows a call five seconds, 15
  before. Right answers that were refused now pass: "Mr." before a name, "six minutes past
  midnight", "none running past 97 seconds", a person's number while somebody else had the phone, a
  mailbox ("in her email"), a code before "from", a text each way told in one part, two calls each
  with its own hour and length. An incoming call with a length that is not marked missed now
  counts as answered also in a log that gives missed calls a length.
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud container
  (no model run): of 140 right answers in two practice sets 4 are refused, 16 before; of 80 answers
  with a wrong part 7 pass, 19 before. In every older set the same number is refused as before. All
  were open while the change was made, so they are no measure of new wording.
- Open: what is left of the 80 (a message's meaning, a short code, a denial) is not this change's.
  The claim search prompt is not signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
