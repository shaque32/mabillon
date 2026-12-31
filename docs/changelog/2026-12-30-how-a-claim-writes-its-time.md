## 2026-12-30: How a claim writes its time: its zone, open and vague times, plain ranges (V-b2)
- Changed: nine finds of the bug hunt of 2026-12-30 (I4, I5, W17, W18, W27, W29, W30, a stated zone
  that stopped the audit, and three found while fixing them), in `core/audit/document_zone.py`
  and `core/audit/loose_time.py` (both new), claim filler 43, the checks (absence 1.4.6, caller
  1.2.7, count 1.6.9, time 1.6.10, weekday 1.2.8, nearest record 1.1.6), phone-zone hold 1.1.1,
  testability 0.6.0 and report 0.60.1.
  1. I5: a document that says "All times in this affidavit are in UTC" had its claims read in the
     phone's zone. The zone is now read, from a closed list of names and a few plain sentence
     forms. Any other sentence that names a zone away from a clock time and speaks of time in any
     number ("every time", "the time of each event", "Time zone: UTC"), of the whole document ("UTC
     throughout") or of what is in that zone ("they are in UTC"), or two that disagree, means its
     timed claims are not tested, and the reason quotes the sentence. Not such a sentence: one that
     says how often or how long ("many times"), what a phone was set to, or where a place is. The
     Timeline, and the Gaps page's dates of claims, follow the same rule.
  2. I4: "9:07 p.m. Eastern", "9:07 p.m. on March 9, 2026, Pacific" and "9:07 p.m. New York time"
     were read in the phone's zone. The zone is now read where it is on the list and is the
     phone's own at that time; any other zone word means not tested. "Local time", "phone time"
     and "device time" after a time are still read as the phone's zone, as on main.
     Eight cities count as a zone, only right before "time": New York, Chicago, Denver, Los
     Angeles, Phoenix, Detroit, Anchorage and Honolulu, each its own zone of the public time zone
     database. The overseer chose the eight. The reason was one practice document that writes
     "Chicago time": without them 16 of its claims were not tested, 4 of them right
     Contradicted. The author of this change had earlier seen zone sentences from sealed test
     documents, opened by a search that was too wide. The reader of a document's zone was written
     before that and changed since only for v5's practice affidavit, the city names and the
     sentences this PR's reviews made up or that were written for its tests
     (`tests/zone_sentences.py`); those sealed documents are not used to test it.
  3. W17: the end that "before March 12", "since March 12" or "after 9 p.m." does not give was the
     model's guess, and a record past it contradicted the claim. An open date now runs to the
     phone's own first or last record, an open time to its day's edge. One older test held the
     guess to be right (`test_an_event_after_a_time_stays_on_that_day`) and now holds the edge.
     A date no phone can have (1970, 9999; `core/usable_time.py`) is never the first or last record.
  4. W18: "at midnight on March 12", "shortly after 9 p.m." and "on the night of March 12, at 1:30
     a.m." were read one way, so a record at the other midnight, 40 minutes later or that night
     contradicted the claim. Such a result now stays open and names the record. A record none of
     the readings fits still contradicts. A count or an absence at a vague time stays open where
     two readings give two results. The nearest-record check no longer offers such a record as one
     at another time.
  5. W27: "never communicated" and "before May 1" run to the phone's own records, which no zone
     moves, so the phone-zone hold no longer moves those ends.
  6. W29: "On June 2, 2026, between 11 p.m. and 1 a.m." took "1 a.m." for a day of June.
  7. W30: "March 3 and 4, 2026", "from March 3 through 5" and like ranges were not read whole.
  8. A phone whose stated zone names a folder of the zone list ("America") stopped the audit in
     five checks.
  9. Found on the way: a time marked HST, AKST or AKDT, or "Eastern Standard Time" in summer, was
     read on the Timeline in the phone's zone or an hour off.
  10. Fixed in this PR's own code review: a range from a day in one year to the same day in
     another, or "June 2 through 5", has both its ends; "the times below are in UTC" is one
     table's zone, so it is not read as the document's; "Signal/Telegram" and "the Face Time calls" are no zones; a
     claim's own "EDT" counts though the model copied less of the claim; the Timeline reads only
     the zone right beside a time; "never" is tested whatever the document says of its times.
  11. Fixed after the Claude duet's review of e5a64ae7: the net for unread zone sentences was a list
     of phrases and passed over the singular ("Every time in this affidavit is in UTC"), so a true
     claim could be Contradicted. It is the rule in item 1 now. Of 44 sentences written for this, 35
     were passed over before and none now. Of 25 more, written after the rule, it missed 2, since
     closed. The tracer's own reader agrees on all of them. No sentence of the 13 practice cases is
     read another way.
  Citation tracer 0.16.1 (eval/fidelity) reads a document's zone, the zones beside its times and
  the two new sentences of the checks without the tool's code.
- Where: PR #419, not merged
- Verified: 370 new test cases; 34 of the first 71 in `tests/test_loose_time.py` fail on the code
  before (the other 37 are neighbours that must not change). Replay of 513 practice claims, 92 of
  them with vague times (stored model answers, no model run), 2026-12-30, cloud container: no
  verdict moves, with the phone-zone question answered or not; two claims not tested before give
  another reason. The 181 signed claims: nothing moves, 0 wrong. The
  150 claims of v5, replayed by the overseer on phones imported afresh: with the question answered
  nothing moves (23 decided with the examiner's accepted evidence, 14 without, 0 wrong). With it
  unanswered V005, which V-b1 made wait, is Contradicted again, rightly: its "7:52 p.m. Eastern"
  is now read as a zone.
- Open: a count at "midnight" now stays open when the two midnights of that day give different
  counts, even if one fits the claim. A range in a US zone the document states may still wait for
  the examiner's answer about the phone's zone, though the answer cannot change it. "At 21:07"
  with no zone is not read as a range. A document sentence that gives its times a zone in words
  outside the rule in item 1 can still be passed over. A count or an absence "after 9 p.m. on June
  2" ends at that day's midnight, as on main.
  "In September and October 2026" is not read as one range (another fix's find).
- Affects: capabilities (more ways to write a time are read; fewer wrong Contradicted), customer-facing
  claims (none changed)
- Status doc: pending: in "Phone time zone", add "a zone the document states for all its times, or
  beside a time, comes before the phone's; one Mabillon does not read means the claim is not
  tested"; in the row on time checks add "words that leave room for a time (before, after, shortly
  after, midnight, the night of) never contradict a record they can mean"; set report 0.60.1, claim
  filler 43, zone hold 1.1.1, testability 0.6.0, citation tracer 0.16.1, checks absence 1.4.6,
  caller 1.2.7, count 1.6.9, time 1.6.10, weekday 1.2.8, nearest record 1.1.6.
