## 2026-12-24: an expert can confirm a named near miss, or a wrong weekday (rules 0.9.0, rule 1c)
- Changed: many false claims stayed Unproven because the phone holds almost what they say: one word
  of a quote changed, another app, a call an hour off, or a date with the wrong weekday. Now the
  audit names it and an expert says whether the claim is about it and wrong about it. Two new
  checks, neither of which decides anything:
  (1) `nearest_record` 1.0.0, run after a core assumption's own checks and only when all of them
  stayed open. A closed list: one message in the claim's time range at most two words different;
  the exact words at another time or on another app; one call between the two that began in the
  stated minute (or the one beside it) but off by 1 hour, 12 hours, 1 day or the zone's offset.
  Nothing is named when a second record fits as well, when another call on the phone fits the
  claim's own time, when the words are another person's, or when the message was forwarded. A
  message on another app, or whose sender no confirmed link settles, is named with that said. When
  the difference is the time, it is named only if the extraction itself records the phone's zone,
  and it says the zone, its source and the time as stored.
  A time the claim gives to something else is never taken as the message's. When the exact words are
  on another app, a side no confirmed link settles is said, and a message somebody else sent is not
  named. When the claim states a call's length, only a call of that length is named.
  (2) `claim_weekday` 1.0.0, calendar arithmetic on the claim's own words. The filler (27) adds the
  row (`claim_date`) for a weekday right before a full date with its own year, outside quoted words.
  No record is retrieved for it and no model is asked. With nothing else to test the claim still
  says "not tested".
  The claim page shows each near miss with two answers and a reason. Only an expert can answer.
  Each answer is an audit log entry that holds a hash of the result and the claim's text, so a
  later audit that finds something else, or an edit, asks again (taking the claim out and putting
  it back does not); "No" takes a yes back. The audit,
  a verdict re-run and verify-bundle read the same answers. A confirmed wrong date prints the
  rule's own sentence right under the verdict, unless the expert overrides it: it does not say that
  the event did not happen.
  The rule's text is the one Arsh signed on 2026-12-24, unchanged. Report 0.49.0.
- Where: branch (not merged)
- Verified: tests/contract/test_rules_090.py, tests/checks/test_nearest.py, tests/test_near_miss.py
  (screen, report, log, lapse on edit, forged answer refused). Random logs: 20,000 small logs in 4
  seeds against a separate reading of the raw rows, 0 different. Replay of 663 development claims:
  no verdict moved; 6 claims gained the date row and nothing else. On those claims 17 show a near
  record and 6 a wrong weekday, all of them signed Contradicted; on the 257 others and the 142
  signed synthetic claims that are not Contradicted, none shows one. `make eval` numbers unchanged.
  A message whose service the phone does not store is not called "on another app" when the claim
  names iMessage or SMS: it may be the one the claim names.
  After three reviews of #391: 12,000 more random logs, with other senders, lengths, unknown callers,
  unnamed apps and services, records stored twice, and times given to other parts of the claim. All
  1,970 near misses named, and what each says about its record, agree with the raw rows. The verdicts
  on the development claims stay the same. The check now names nothing when a second record may be
  another message or call (another or no sender, another app, direction or length), when the record
  is on the phone of somebody the claim does not name, when the phone logged a message as sent by its
  owner and the claim says the other side sent it, or when a longer message holds the claim's own
  words in other capitals. It says which phone logged a call and which way, and when no app is named.
  After the review of 024bca86: rows stored more than once count as one message only when every two of
  them are within a minute of each other, so the answer no longer depends on the order of the rows.
  The report's trace names the expert whose answer a near miss rests on, and a verdict the expert
  overrode no longer shows "Wrong, as an expert confirmed" on the claim page.
- Open: the shapes were chosen on the development phones, so how often a near miss is shown wrongly
  on a new phone is unverified. Left out because they did badly: a call of another length, fewer
  calls than claimed, and exact words from another sender.
  Known limit, kept as it is on Arsh's decision (2026-12-25): if a true claim's own message is
  missing from the phone data, the same words on another day, or from another sender, can make the
  claim read Contradicted.
  A wrong weekday beside December 31, 9999, the last date there is, is not named.
- Affects: capabilities (a new verdict path that needs an expert)
- Status doc: pending: rules 0.9.0 with rule 1c (a near miss an expert confirms contradicts); checks
  nearest_record 1.0.0 and claim_weekday 1.0.0; template claim_date; filler 27; report 0.49.0
