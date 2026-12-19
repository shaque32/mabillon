## 2026-12-19: Two stored rows of one message with no words never pass a count (#334)
- Changed: count check 1.4.0 to 1.4.1 (`core/audit/checks/count.py`, `look_alike_groups`;
  renumber at landing if another count bump lands first). The look-alike rule skipped rows with
  no words, so one picture-only MMS stored twice (a store read twice, or a copy no importer
  pairs) counted as two messages, and "Alice sent the owner at least 2 messages" could pass on
  it (import check 2026-12-19, any source). Rows with no words now repeat one another like
  rows with the same words: within TWIN_S seconds, on any app, sender or direction. Calls
  already had this hold (`_possible_twins`). A look-alike group only holds a count open, never
  passes or fails it, so the change can only move a count to inconclusive. When such rows hold
  a count, the check's line says why: the rows "have no words beside another row with none (a
  picture or attachment alone, which may be one message stored twice)".
- Where: PR #334 (on the v6 freeze list, validation overseer).
- Verified: in the cloud container, 2026-12-19. tests/test_count_look_alike.py: one picture
  message stored twice holds "at least 2" (fails before the change), rows with no words far
  apart or beside a worded row stay apart; tests/checks/test_unit.py runs the same shape
  through the count check (held, with the line; fails before) and passes once the copy has
  words of its own. Checks suite passes. Free replay of 663 stored
  claims (a13, iOS 15, v5, X6) against main 18b68c6d (cloud container, 2026-12-19, free replay
  via the v5-accuracy thread's recount tool; not in the repo): no verdict, tier or assumption
  change, 0 false, though the three phones hold 135 no-text rows within 2 s of another. Built
  as patch count-no-text-look-alikes.patch on main 18b68c6d. `make eval` the same.
- Open: two different picture messages a second apart (a burst) now also hold a count open
  when the claim's number falls between them; no stored claim does. Attachment names are not
  on the checks' rows, so they cannot split such a burst.
- Affects: capabilities (fewer code-checked counts over no-text duplicates); no privacy or
  performance effect; customer claims unchanged.
- Status doc: pending: in the checks section, set count to 1.4.1 and add "rows with no words
  within 2 seconds may be one message and hold a count open".
