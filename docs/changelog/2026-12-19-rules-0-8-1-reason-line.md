## 2026-12-19: Rules 0.8.1: no untrue Rule 3c' sentence where rule 3c'' holds a claim (#335)
- Changed: verdict rules 0.8.0 to 0.8.1 (`core/audit/rules.py`, signed: Arsh approved this
  exact diff on 2026-12-19 08:31:26Z, card "Approved, apply as drafted"; direction chosen
  08:21:26Z, "Keep the rule, fix the false line"). When rule 3c'' keeps code checks from
  carrying a claim, the "Rule 3c:" reason no longer ends with "Rule 3c': code checks alone do
  not cover every core assumption, or an exact count needs an expert.", which was untrue there:
  the checks did cover every core assumption (Claude duet on #316, e764eda). No verdict changes.
- Where: PR #335 (branch claude/project-thread-ddzsgu), targeting main after #316 merged.
- Verified: in the cloud container, 2026-12-19. tests/contract: a new test checks the sentence
  is gone where 3c'' held the checks back and still given where the checks do not carry the
  claim; three RULE_VERSION pins move to 0.8.1. Free replay of 663 stored claims (a13, iOS 15,
  v5, X6) against #316's f0bbda6: 0 verdict moves, 0 false; the reason text changed on 27 X6
  claim decisions, each with a Rule 3c'' reason. `make eval` identical.
- Open: rule 3c'' is lifted by an accepted support on any core row of the claim, kept as
  signed by Arsh's 12-19 ruling.
- Affects: report trails (one untrue sentence removed); no capability, verdict, privacy or
  performance change; customer claims unchanged.
- Status doc: pending: set the verdict rules version (the Rule version line, the
  Verdict pipeline row and the Outcome table header) to 0.8.1, adding 0.8.1 #335 to the
  version history; leave contracts and report version numbers as they are.
