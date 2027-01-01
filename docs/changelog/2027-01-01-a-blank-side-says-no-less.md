## 2027-01-01: A blank side holds a count open as the same side written out does (count 1.6.16)
- Changed: "at most one message between Marcus Reyes and 2125550111" was SUPPORTED (checked) where
  the phone's own "+12125550111" is confirmed as Reyes's and a message from a number nobody is tied
  to leaves the phone's side blank. The same message with that side written out already held the
  count open. `_spellings` in `core/audit/checks/_elsewhere.py` passed over another spelling of a
  party's number when it was the other party's account. It no longer does, so "at most", "exactly"
  and "no contact" stay open there too, for calls and for messages stored with no side. Nothing is
  joined or counted that was not before. A confirmed fact that gives the two spellings to two people
  still tells them apart. Found by Grok on #425; main had it before #425 too.
  Versions: count 1.6.16, absence 1.4.13.
- Where: local only
- Verified: 2027-01-01, cloud container, no model run, on #428's 663caf58. 20 new cases in
  `tests/test_untied_counts.py`, 10 of which fail without the fix. Replay of 663 stored claims and
  181 signed ones: no verdict moves. 3,000 made-up logs in which a record leaves a side blank or
  writes it out: a blank side passes where the written one is open only when the count still fits an
  "at most" or a confirmed fact rules the record out.
  2,400 more, with the phone's own number confirmed as Reyes's, compared with every reading of who
  used the numbers: 9 passed that could be false on 663caf58, 0 now, and no more stay open.
  Related tests (98 files): 8,251 passed, 82 expected failures. `make eval` gives
  the same numbers, with 0 false supported.
- Open: a record with that side written out holds an "at most" open even where it would still fit
  the number claimed, and where a confirmed fact rules it out; with the side blank the count passes
  there, rightly. That was so before.
- Affects: capabilities (fewer wrong "supported", more "unproven"), customer-facing claims (none
  changed)
- Status doc: pending: in the row on deterministic checks, set count 1.6.16 and absence 1.4.13.
