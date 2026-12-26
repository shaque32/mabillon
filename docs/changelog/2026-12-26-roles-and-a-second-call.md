## 2026-12-26: Claim search: a role no record holds is open, and a second call rests on its own record (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_roles.py`, new, and
  `core/audit/claim_who.py`). A word such as "the supplier", "her courier", "the victim" or
  "QUILL's brother" for the sender, the caller or the receiver of the claim's own message or call
  is open, a part of its own, unless a phone or the case calls that account so or its message says
  so. What a message says of such a person is let through. "The caller was X", "X was the one who
  wrote it", "a call from "Shep" (X)", "X and Y were connected by phone" and "X's call to Y" now
  put X on a side. A first name of one named person does not fit an account tied to another. When
  a claim has the same two in touch again at a second clock time, the record cited for that time
  must be between those two. Records do not differ from who a claim names when one of two cited
  leaves that side blank. A list of three senders over several records now passes.
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search. Stored answers replayed on 2026-12-26 in a cloud container
  (no model run): no right answer that passed before is refused, no wrong one that was refused
  passes. In the older made-up attack suites fewer wrong answers pass than before (names and
  counts: 7 of 118, was 44). These were open while the change was made.
- Open: "one of her buyers", "members of the crew" and a named person's role in apposition
  ("ADEYEMI, the supplier,") are not refused. The claim search prompt is not signed, so no case
  uses this checker.
- Affects: capabilities
- Status doc: no change
