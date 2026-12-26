## 2026-12-26: Claim search: what is told of one message or call rests on one record (no PR yet)
- Changed: the checker of claim search answers let through a sentence about one call or message
  whose parts were each shown by a different record, none of which bears out the whole ("at 9:33
  a.m." from one call, "LIND called" from the next). A new check (`core/audit/claim_one.py`) reads a
  stretch of a claim that tells of one act for certain (one act, one time of day, no word of a
  second event) and refuses a part when every message or call it cites is plainly another one: at
  another time or day, between other sides, of another length or with other quoted words than the
  parts called shown give. It also refuses a right detail said to differ by such a neighbour, a side
  that one record leaves blank filled in from a second one, and a call minutes away from the claimed
  minute when another between the same two sides began at that very minute. A sentence of two events,
  or one it cannot place, is let through. Who asked is now read from "upon her asking", and "X,
  giving the name Y, wrote" is of X (`core/audit/claim_who.py`); "a minute and a quarter" is 75
  seconds (`core/audit/claim_times.py`).
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud container
  (no model run): of 70 made-up wrong answers 11 pass, 26 before; of 300 made-up attack answers 22
  pass, 22 before; of 968 right answers in fresh wording 14 are refused, 16 before.
- Open: a sentence that counts several calls is held only to its sender and receiver. The claim
  search prompt is not signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
