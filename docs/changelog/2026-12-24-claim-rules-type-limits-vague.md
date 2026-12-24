## 2026-12-24: Code rules for a proposed claim's type, dropped limits and vague wording
- Changed: three checks by code on what the model proposes, after the claim extraction checks of
  2026-12-15 and 2026-12-24 failed bars B3, B4 and G1. None changes a claim's words.
  (1) `core/claims/safe_type.py` (1.0.0): a communication, timing or count claim that rests on
  something outside the phone's records (an event in the world, a place, who a person is, what
  words meant) is stored as event, identity, content meaning or role, never the other way. The
  model's raw answer stays in the model calls, and the `claims.proposed` audit entry gains
  `retyped` (claim, from, to, words) and `type_rules_version`; Set up shows the change.
  (2) `core/claims/limits.py`: a proposed claim that drops a limit of the sentence it came
  from (about, at least, only, not, none of, according to, the period or app of an absence), or
  says "not" where its paragraph never does, is marked on Set up with the words. (3) `core/claims/guard.py` 1.2.0: every claim
  type; words that point outside the claim ("row 5 of Table 1", "that number", "later that
  night"); a clock time, telephone number or account is an anchor only with a date. "Accept all"
  leaves (2) and (3) for one-by-one decisions, as it does an unwritten name.
- Where: local only (branch local/claim-rules, not pushed)
- Verified: tests/test_claim_safe_type.py, test_claim_limits.py, test_claim_guard.py,
  test_claims_left_out.py, test_start_case.py. Counted on the stored, graded proposals (no model
  call), 2026-12-24 set (d1-d6, pass 1 and pass 2; d6 has no pass 2): unsafe types 25 and 16
  before, 0 and 0 after, with 7 of 143 and 4 of 113 safe claims also moved; lost limits marked 4
  of 4 and 4 of 4 (none before), with 16 of 386 and 12 of 314 good claims also marked; vague
  communication and timing claims held 14 of 14 and 11 of 12 (7 and 4 before). 2026-12-15 set
  (case01, case03-06; pass 1 and pass 2): unsafe types 52 and 55 before, 1 and 4 after, with 36
  of 205 and 38 of 195 safe claims also moved; lost limits marked 12 of 20 and 8 of 13; vague
  held 72 of 80 and 66 of 75 (64 and 60 before). The rules were written against these sets, so
  the counts show no regression, not a rate for new documents. `make eval` was not run.
- Open: moving a type costs verdicts: 40 of 227 gold communication, timing and count claims
  would be moved (14 of them labeled supported, 1 contradicted), and an event claim has no count
  check and no checks-alone support. About one good proposal in eight waits for a one-by-one
  decision on the 2026-12-24 set. Not caught: a split claim that drops its sentence's period, and
  a vague name for a thing in the world ("the second controlled purchase"). The share of vague
  proposals itself is unchanged; that is the prompt's job.
- Affects: capabilities
- Status doc: pending: in "Other versions (main)", change "claim proposal guard 1.1.0
  (`core/claims/guard.py`, #301)" to "claim proposal guard 1.2.0 (`core/claims/guard.py`), claim
  type rules 1.0.0 (`core/claims/safe_type.py`)"; in the "4. Claims" row, replace the sentence
  starting "\"Accept all\" leaves" with "Code moves a communication, timing or count proposal that
  rests on something outside the phone's records to a type checks alone cannot support, logged
  and shown (`core/claims/safe_type.py`). \"Accept all\" leaves for one-by-one decisions a proposal
  that does not say which record it means (`core/claims/guard.py`), leaves out or changes a limit
  of its paragraph (`core/claims/limits.py`), or writes a name its paragraph does not"; in "Claim
  proposal.", replace "Since #301, \"Accept all\" leaves communication and timing proposals with no
  quote, clock time, telephone number, account or file name for one-by-one decisions
  (`core/claims/guard.py`)" with "\"Accept all\" leaves proposals that do not say which record they
  mean, or that drop a limit of their paragraph, for one-by-one decisions
  (`core/claims/guard.py` 1.2.0, `core/claims/limits.py`)".
