## 2026-12-15: rules 0.8.0, rule 3c'': a phone-owner stipulation alone never carries a checked claim
- Changed: `core/audit/rules.py` 0.7.0 -> 0.8.0, signed by Arsh 2026-12-15 20:45Z ("Approved,
  apply as drafted" on the rules 0.8.0 revised decision card, and "approved" in the v5 accuracy
  thread), applied verbatim from the signed diff. New rule 3c'': when any core assumption names
  a person whom a confirmed phone-owner stipulation covers, code checks alone no longer make the
  claim SUPPORTED. A stipulation says whose phone it is, not who used it, so such a claim is
  supported once an expert (or counsel) accepts its supporting record; until then it stays
  UNPROVEN with a "Rule 3c'':" reason per such assumption. Failed checks still contradict as
  before; expert and counsel bases are unchanged; claims naming no person, or a person with no
  confirmed stipulation, are unchanged. Why: the overseer's X6 claim-extraction check (case03
  R009) found a wrong code-checked SUPPORTED, and case03 C03, C04 and C17 on their signed sheets
  were checked only through the owner stipulation (Arsh chose option B, 2026-12-15 08:01Z).
  Also: `core/report/why.py` gives 3c'' a plain line ("Passed Mabillon's checks against the
  phone records, but it names a person only through the phone-owner stipulation ...") and its
  rule pattern accepts two primes; `docs/METHODS.md` and `docs/demo.md` describe 3c''
  (demo: C05 now starts "Support found: do you agree?", 8 supported, 9 unproven, and turns
  expert-confirmed once the presenter accepts it, as before); `eval/demo.py` comment;
  `packaging/smoke_ui.py` now looks for C05's "Support found: do you agree?" on the claims
  queue. `core/review/status.py`: a claim 3c'' holds with no supporting record left to review
  shows "Phone owner, not user" (not "Other verdict rule") and waits on the expert (Claude
  review on #316).
- Tests moved by the rule: contract version pins (0.8.0; the 0.7.0 file's own pin removed, as
  0.6.0's was); `tests/contract/test_rules_080.py` (new, 12 tests). Demo tests: C05 starts
  UNPROVEN with a 3c'' reason, 5 claims need you, served pages show `sup-confirmed`; the
  checked-mark and "Records found" UI tests give C05 the 0.7.0 checked verdict in memory.
  Override tests (`test_override_checked.py`, `test_verdict_override.py`): withdraw item1's owner
  stipulation and re-decide first, so C05's stored checks carry it and the checked-override path
  is still exercised. `test_fill_calls.py`: four end-to-end call claims naming PETROV assert
  "every core assumption covered by its passing checks, held only by 3c''" instead of SUPPORTED.
  Rule-pack harness (`eval/rulepacks/harness.py`): sets 3c'' aside by default (leaves confirmed
  phone-owner stipulations out of the verdict; checks still read them), since every carrier
  claim names SUBJECT-1, the TARGET LINE's stipulated owner, and with 3c'' no claim could be
  SUPPORTED, so the gate could not tell a good pack from a bad one; `owner_rule=True` keeps the
  product's behaviour, and a new test shows every true reference claim then waits on 3c''.
  Its printed report and JSON (`owner_rule`) say on their face that 3c'' was set aside and how
  many claim runs code would carry with it (0 of 20 on the reference pack).
  Claude duet on e764eda (display only, not the signed file): the screen's "Phone owner, not
  user" line and the report's 3c'' plain line said the claim waits for an expert to accept a
  supporting record whenever a 3c'' reason stood, also when rule 3e or 3d held it too, which an
  accepted record does not lift. Both now show that promise only when 3c'' (beside the generic
  3c line) is the only rule holding it (`core/review/owner_rule.py`); otherwise the screen shows
  "Other verdict rule" and the report says its checks alone cannot make it supported. Tests:
  tests/test_owner_rule_display.py (the 3e case).
- Where: PR #316 (branch `claude/project-thread-9m4mxv`, from main `9ad7db67`), unmerged.
- Verified: `make eval` (cloud container Linux x86_64, 2026-12-15): case01 gated 1.00 PASS, 0
  false supported (unchanged); case01 unreviewed 0.70 -> 0.55, 0 false supported (report only;
  its code-checked supports name a stipulated owner); case02 aggregate 0.90, 0 false supported
  (unchanged). Free replay of stored filler answers and labels (no model call, $0, recount tool
  in baker/validation/coverage-recount), main `9ad7db67` against this branch, verdicts without
  labels: v4 A13 D064 D065 D077 D098 D122 D133, iOS 15 B01 C24, v5 V008 V032 move SUPPORTED ->
  UNPROVEN (all gold SUPPORTED, all checks still pass); nothing else moves; 0 false Supported and
  0 false Contradicted before and after on all three phones. Full suite: all pass except the
  local-only encryption tests (no sqlcipher3 in the container; CI runs them).
- Open: two points in the signed wording, recorded here and left as signed (Claude review on
  #316): (1) 3c'' lifts once an expert accepts any supporting record on the claim's core
  assumptions, not necessarily on the owner-named row (the signed text says acceptance of its
  support, per claim); (2) when 3c'' takes away the checked basis, the generic "Rule 3c': code
  checks alone do not cover every core assumption, or an exact count needs an expert" line
  still prints beside it, though every core assumption is covered (the plain-language "why"
  line gives the 3c'' reason). Arsh ruled on both on 2026-12-19 08:21:26Z ("Keep the rule, fix the false line" on the overseer's card cmsg_01Tcd6eEyYCVzMTtqNQCETjWFFBcriPK3Gc5EYExXZUdRC: "316 merges as signed. A small 0.8.1 diff removes one untrue reason sentence from report trails; you approve its exact wording before the v6 tag."): point (1) is kept as signed by his decision; point (2) is fixed in a separate signed rules 0.8.1 change after #316. rules.py here stays byte-exact as signed. 3c'' fires on any core assumption naming a covered person, including a person who also
  has a confirmed identity link to the account used (expert acceptance of the record clears it).
  Code-checked SUPPORTED now comes almost only from claims naming accounts, numbers or the phone.
  v5 replay numbers are regression evidence only (v5 is development data); v6 measures. Synthetic
  and public data, not real-case validation.
- Affects: capabilities (a verdict path: fewer code-checked SUPPORTED, more claims wait for the
  expert); customer-facing claims (the demo's C05 no longer shows "Supported by the records (code
  checks)" before the presenter accepts it); privacy and performance no change.
- Status doc: pending: Header "Rule version" line: 0.8.0 on main (add "0.8.0 #316").
  Pipeline table row 11: "applies rules 0.8.0". Outcome table heading: "(rules 0.8.0)", and in
  the code-checked Supported row add "and no core assumption names a person a confirmed
  phone-owner stipulation covers (rule 3c'', rules 0.8.0; such a claim waits for the expert)".
  Claims table rows 1 and 8: `RULE_VERSION = "0.8.0"`; row 2 add "except a claim naming a
  stipulated phone owner (rule 3c'', 0.8.0)". case01 unreviewed accuracy (results section and
  the eval table): 0.55 (0.70 before rules 0.8.0).
