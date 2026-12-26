## 2026-12-26: Claim search: the wording of affidavits, indictments and findings of fact (no PR yet)
- Changed: the checker of claim search answers (`core/audit/claim_*.py`) refused right answers for
  how the claim was worded. It now reads: "said telephone" as the one just named; lengths in words
  ("a minute forty-seven", "a hundred and two seconds") and "in excess of", "upwards of", "no fewer
  than"; "thereafter" and "had passed" as a gap; clock times in words; "the regular phone" as no
  habit; courts, judges and juries as speakers of the claim, not parties; a service named by its own
  automated message; the other phone's entry of a call as showing that it was answered; a voicemail
  as received. An hour that the message itself names is let through. Now refused: a wrong count
  after "on or about" or "the court finds that", which was taken for reported speech and not
  counted; "differs" on what a reader did after an automated notice, when only the notice is cited.
- Where: local only (a worktree branch; not on main).
- Verified: unit tests of claim search (new: `tests/test_claim_search_styles.py`). Right answers
  with claims rewritten in these styles, checked on 2026-12-26 in a cloud container (no model run):
  first-run refusals were 12 of 100, 7 of 100, 12 of 100, 2 of 99 and 1 of 55, with fixes between
  the rounds. Of 44 answers with one detail of the claim changed, 6 pass, 7 before.
- Open: the rewrites were written by the agent that changed the checker, so other wording may be
  refused more often. Changed details still pass in some forms (the length of a voicemail beside an
  open sender, a share by order such as "the first and third"). The claim search prompt is not
  signed, so no case uses this checker.
- Affects: capabilities
- Status doc: no change
