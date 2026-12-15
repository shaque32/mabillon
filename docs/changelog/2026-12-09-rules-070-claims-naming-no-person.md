## 2026-12-09: rules 0.7.0, rule 3d'': a checked time on a claim naming no person (#288)
- Changed: `core/audit/rules.py` 0.6.0 -> 0.7.0, signed by Arsh 2026-12-09 03:31Z ("Approve all
  three" on the decision card in the v5 accuracy thread, on the exact diff). Rule 3d' (an open
  model "complicates" on a core time assumption whose checks all passed and named records does
  not block a code-checked SUPPORTED) now also applies to a communication, timing or count
  claim with no core identity assumption when no core assumption names a person in
  `person_ids` (only accounts, numbers or the phone), on the reading that such a claim has no
  "who" for an identity check to settle. Empty `person_ids` do not prove that, since an account
  may belong to a person the claim names (see Open). A claim that names a person in
  `person_ids` on any core assumption keeps the 0.6.0 guard. A label any
  reviewer accepted still blocks, accepted expert or counsel support still takes its own basis,
  and the label stays listed for the expert ("Rule 3d': ..."). A supported communication claim
  requires a core identity assumption (rule 3e blocks one without it, for example when the
  filler dropped the sender row), so in practice this reaches timing and count claims. Why: v5 V063 ("The SECOND PHONE's call log records its outgoing call to ... at 5:40
  p.m.") stayed UNPROVEN on a model flag about a time the check had computed.
  `core/audit/invariants.py` accepts the same case (Claude review on #288: without it every 3d''
  SUPPORTED failed the invariant check, which rolls the claim back and stops the run), and
  `docs/METHODS.md` describes 3d''.
- Where: PR #288
- Verified: free replay of stored filler answers and stored labels (no model call, $0, recount
  tool in baker/validation/coverage-recount, cloud container Linux x86_64, 2026-12-09), main
  `39e3fa8` against this branch: v5 V063 UNPROVEN -> SUPPORTED (gold SUPPORTED), v5 correct
  61 -> 62 of 150; Android 13 and iOS 15 dev phones unchanged; 0 false Supported and 0 false
  Contradicted on all three, with and without labels. New tests in
  `tests/contract/test_rules_070.py`; the 0.6.0 test for a claim without a core identity
  assumption now uses a time that names a person and still blocks. Eval and full suite: see
  the PR body.
- Open: rule 3d'' reads `person_ids` only. A claim whose named person the filler bound only
  through an account (a confirmed identity link or a phone-owner stipulation), with no core
  identity assumption, would pass 3d'' with that person's account doubt unread; not seen on the
  three replay phones (every timing or count claim there that names a person carries the
  person in `person_ids`), and closing it needs Arsh's call (Claude review on #288). The same
  holds for a party given only as a handle or display name (`params.handles`): 3d'' does not
  read handles, so such a claim also passes as naming no person (Claude review on #289). The
  follow-up Arsh asked for ("fix gap later") covers both. A 3d'' pass
  shows the same "Rule 3d':" reason line as a 3d' pass. v5 is development data now (its key shaped this change), so the +1 overstates a fresh
  set; v6 measures it. A person named only on a non-core assumption does not keep the guard
  (rule 3d'' reads core assumptions, as 3d' does). Synthetic and public data, not real-case
  validation.
- Affects: capabilities (a verdict path); customer-facing claims (a few more claims can show
  "Supported by the records (code checks)" with a model flag listed)
- Status doc: pending: Header "Rule version" line: 0.7.0 on main (add "0.7.0 #288"). Section 4
  bullet "Verdicts come from code or the expert": "rules 0.7.0". Section 4 "Opus's influence on
  verdicts", rule 3d' sub-bullet: replace "on a code-checked claim with a core identity
  assumption" with "on a code-checked claim with a core identity assumption, or whose core
  assumptions have no person_ids (rule 3d'', rules 0.7.0, #288; it can pass when an account
  belongs to a person the claim names, a known gap with a follow-up owed)". Pipeline table row 11: "applies
  rules 0.7.0 (0.6.0 #275, 0.7.0 #288)". Outcome table heading: "(rules 0.7.0)", and in the
  code-checked Supported row after "in a claim with a core identity assumption" add "or whose
  core assumptions have no person_ids (rule 3d'', #288; an account that belongs to a named
  person is not detected)". Claims table rows 1 and 8:
  `RULE_VERSION = "0.7.0"`.
