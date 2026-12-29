## 2026-12-24: "exchanged messages" has no one sender (rules 0.10.0, rule 3e')
- Changed: rule 3e wants a sender row on every communication claim. "The phone exchanged Signal
  messages with X" singles out no sender, so it could never be Supported, whatever its checks said.
  Now a core count that needs at least one message each way (`each_way`) stands in for the sender on
  a communication claim that has no core sender row. When a core row names a person, checks alone
  never carry the claim: an expert or counsel must accept its support. A count between two sides
  always names at least one person today, so every such claim waits for a reviewer. The rule's text
  is the one Arsh signed on 2026-12-24; one paragraph is wrapped at other places, no word changed.
  - As for every count, a reviewer who accepts one supporting message covers the row even when the
    count itself stayed open, so the claim can read Supported while the phone shows one side only.
    The claim page and the report (0.50.0) then say that the count of a message from each side is
    still open, and that the verdict rests on what the reviewer accepted.
  - Whenever a check on a part that has to be true is still open on a supported claim, of whatever
    kind, the page and the report no longer say "every part of the claim that has to be true is
    backed". They say who accepted evidence and that a check is still open, and that part's own
    line names the check. The verdicts do not change.
- Where: branch (not merged)
- Verified: tests/contract/test_rules_0100.py; tests/test_exchange_still_open.py (one side's
  messages only, one accepted, by an expert and by counsel). tests/test_why_lines.py
  and tests/test_backed_beside_open_check.py (every mix of claim kind, reviewer and open check
  through the rules, and 12 mixes on case01's pages and report). Random logs: 20,000 small logs in 4
  seeds against the raw rows: the count never passed without a message from each side, and no claim
  became Supported by checks alone. Replay of 663 development claims: 3 claims lose the rule 3e
  reason, all three signed Supported; no verdict moved, since each names the phone's owner and waits
  for a reviewer.
- Open: whether a reviewer then settles those claims is unverified, since no stored run labelled
  records for that count. The list of claims does not show that a count is still open; the claim
  page and the report do. "Had four Viber calls with" is not covered: a call count has no each-way
  field.
- Affects: capabilities (a verdict path that needs a reviewer)
- Status doc: pending: rules 0.10.0 with rule 3e' (an exchange of messages needs a message each way
  instead of one sender)
