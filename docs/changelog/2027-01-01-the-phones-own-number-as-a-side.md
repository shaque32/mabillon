## 2027-01-01: A count about the phone's own number waits too (count 1.6.15)
- Changed: two wrong "supported" answers left after the count fix (#423), both also in the versions
  before it. `untied_rows` and `may_use` in `core/audit/checks/_elsewhere.py`.
  1. "At most one message between Marcus Reyes and +12125550111", where that number is the phone's
     own and nobody is tied to it, passed although the phone also holds a message from a number
     nobody is tied to with the phone's own side left blank. That blank side is the number the claim
     names, so the count now stays open. Found by CodeRabbit and the merge lane on #422.
  2. The same claim with the number written "2125550111", where the case also holds an account
     written so, passed over every such message on the phone's own "+12125550111". The two
     spellings are still never joined. But a message or call between a number nobody is tied to and
     an account that may be a party's number in another spelling (`other_forms`) now holds "at
     most", "exactly" and "no contact" open. A confirmed fact that gives the two spellings to
     two people tells them apart, as before, and a spelling an expert said is not that person's
     holds nothing. This holds for any party's number, not only the phone's own.
  One line is new: messages stored with no side in the chat of such a spelling that a confirmed link
  ties to someone. The citation tracer reads it without a change. "At least", and a count that
  already fails, do not change. Versions: count 1.6.15, absence 1.4.12.
- Where: PR #425, merged on its own, not carried by #377
- Verified: 2027-01-01, cloud container, no model run. 28 of the 40 new tests in
  `tests/test_untied_counts.py` fail on main b19bd892; all pass now. Replay of 663 stored claims
  and 181 signed ones: no verdict moves. 5,400 made-up logs about such a number, each count compared
  with every reading of who used the numbers and of whether the two spellings are one line: none
  passes that could be false, and none fails that could be true. On b19bd892, 35 of 800 of them
  passed that could be false, and as many stayed open though true in every reading.
- Open: a number written with seven digits, or a claim that names an account the case does not
  hold, is read as before.
- Affects: capabilities (fewer wrong "supported", more "unproven"), customer-facing claims (none
  changed)
- Status doc: pending: in the row on deterministic checks, after the count 1.6.14 edit of
  2026-12-31-numbers-nobody-is-tied-to.md, add ", also where that side is the phone's own number or
  may be written another way (count 1.6.15)"; set count 1.6.15 and absence 1.4.12.
