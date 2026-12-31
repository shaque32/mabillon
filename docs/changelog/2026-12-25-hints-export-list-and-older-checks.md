## 2026-12-25: Four small fixes from CodeRabbit's review of #391: hints, the export list, older checks (#399)
- Changed: what its review of the signed rules' PR found outside the rules:
  - The hint that names the nearest record (check 1.1.3) took two stored copies for one
    message when their sender matched and any one recipient did. Now everybody on either copy must
    be matched on the other. It also finds the closest words of a very long message without
    slowing down with the square of its length.
  - A call whose row names neither side now keeps such a hint silent at any length and in any app,
    since it could be the call the claim means. One on a phone that is only a third person's does not.
  - Of one message stored on both sides of midnight, the hint names the copy inside the claim's
    time, whatever order the rows are stored in.
  - The list an examiner reads before an export says how many dismissed evidence items stay in the
    bundle when "dismissed" is left out, and why: a count's verdict rests on them, the verdict was
    decided before the dismissal, an override cites them, or, with "history" in, they belong to an
    earlier audit.
  - Re-running the verdicts of an audit made under older rules now says that the checks are that
    audit's, and that a check added since runs only in a full audit (app and `mabillon redecide`).
    It says the like when only a check or the assumption filler has changed since.
- Where: main (#399, merged 2026-12-29)
- Verified: `tests/checks/test_nearest.py`, `tests/checks/test_stated_minute.py`,
  `tests/test_rules_count_number.py`, `tests/test_redecide_carry.py`. Free replay (no model call,
  cloud container, 2026-12-25): 663 claims, no verdict moved.
- Open: a re-run still does not run the newer checks itself. It says so and leaves the full audit
  to the examiner.
- Affects: capabilities (hints, the export list, the message after a re-run). No verdict changes.
- Status doc: no change
