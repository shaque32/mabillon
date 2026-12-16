## 2026-12-16: A recipient that writes the sender's own number is no receiver
- Changed: the checks no longer read a message recipient as a receiver when it is another
  account that writes the sender's own phone number (`_receivers` in
  `core/audit/checks/_common.py`).
  - Numbers are compared by digits; the "1" of an 11-digit North American number is dropped.
  - A row left with no other receiver is `incomplete`. Absence and count then hold it open, the
    time check cannot fail on it, and the weekday check cannot pass on it.
  - The same account listed as both sides (a note to self) is left as written.
  - New check versions: absence 1.1.1, count 1.4.1, time 1.2.2, weekday 1.0.4.
  - Why: the import check of 2026-12-16 (finding F1) found a UFDR import that stored an incoming
    SMS to the phone with its sender, written without "+1", as the recipient (a12 11 messages,
    a13 1). The phone's own side was missing from those rows. Contact between that number and
    the owner then dropped out of the pair: absence could pass, a count could come up short,
    and a quoted time check could fail on a copy outside the window.
  - It also closes one contrived false pass. A person tied to the "+1" form, claimed to have
    texted the bare form, matched the bad row.
  - The ingestion thread fixes the importer itself; this guard covers rows already stored, and
    any importer that repeats the step. Finding F2 (a sender also listed among its own
    recipients, iOS Clubhouse) changes no check outcome and is not guarded.
- Where: local only (patch for the PR after #311; the overseer set it off the v6 freeze list)
- Verified: tests/checks/test_own_number_receiver.py adds 6 tests. The 4 guard tests fail
  without the guard:
  - absence holds open;
  - time cannot fail;
  - count "exactly" does not pass;
  - the contrived claim stays Unproven through `decide_verdict`.
  The 2 controls (true copy still fails absence; note to self left as written) pass with and
  without the guard. Replay on main 2d77f71 (stored a13, ios15 and v5 runs, plus the X6
  claim-extraction runs, 663 claims, no model): no verdict or tier moves; only check version
  strings change. 0 false Supported and 0 false Contradicted on the three gold phones. A
  corrected-row counterfactual on the stored a13 and iOS 15 databases changed 0 of 256 claims.
- Open: account parties are still matched by app and identifier as written. A party that holds
  only one of the two number forms of a person ("+19109780002" or "9109780002" on Native
  Messages) still misses rows written with the other form. That is separate from this guard.
  Check versions will be renumbered against the PRs that land first.
- Affects: none (verdict paths hold open on rows they used to read; no capability or claim change)
- Status doc: no change
