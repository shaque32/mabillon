## 2026-12-25: An order word never makes a far record "Matches" on the timeline (#394)
- Changed: on the timeline, on the screen and in the report (`core/timeline/check.py`, report
  0.53.0), a row whose sentence orders its record against the stated time ("after that call",
  "then", "later", "before that") now prints "Matches" only when the record is also at the stated
  time, by the same test as a row with no order word. A record in the stated order but outside
  that time gets the new status "Not at the time": "The document places the message "..." after
  the stated time, and the record is 16 days 16 h after it (...): in that order, but not at the
  stated time." A date with only an order word that takes no object ("On March 1, 2026, PETROV
  then told REYES ...") reads as that date, so a record 16 days away differs, as it does with no
  word. A date with "after", "before", "following" or "prior" and its object beside it ("On
  March 1, 2026, before he drove home, PETROV told REYES ...", "After his arrest on March 1,
  2026, ...") may date the message or another event, so it reads no order and is never flagged:
  away from the date it is "Not at the time" ("The sentence uses the word "before" with the
  date, so Mabillon cannot tell whether the date is the message's own. The record is ..."), on
  it, "Matches" with no word on order (overseer, 2026-12-25; before, "before he drove home"
  printed "Order differs" on a plain sentence). A record named before its date is ordered by
  the words between the two only, not by the quote's own words or the date's ("... after March
  1, 2026" is the open end it states). A distance the sentence gives ("two weeks later", "Two
  days after March 16") is not read, so it never matches and says so. Words of both orders read
  no order. Words in quotes and in a relative clause ("the same person who had texted SUBJECT-2
  a song two weeks earlier tried to call") are not read for order, and "prior" alone ("the
  phone's prior user") is no order word. Beside a clock time, "after" or "before" with an event
  of its own ("before he drove home") reads both ways too; "after that call" still orders.
  A distance also counts when it is worded "later that month", "earlier in March", "weeks later",
  "some time later", "at a later date", "two weeks on" or "the same month"; "later that day" is still that day (Claude review of #394).
  "Matches" no longer says "in the order it states": within the tolerance a record may stand on
  either side. A record within the stated time in a sentence whose distance or order is not
  read gets the chip "Distance not read". A sentence whose negation governs the named record,
  before it in its own clause ("logged no calls from (919) 916-3476 on July 26, 2024", "No
  message ... was sent", "did not send ...", "is missing a message ..."), gets the chip
  "Absence not checked": the records it names stay listed, and none matches or contradicts it.
  Any other sentence with a negation word before the record ("did not say who the money was for
  when he texted REYES ...", "no one told ...", "denied that ...", "failed to tell ..."), or after it up
  to an "and" ("... was never sent", "..., but the phone does not hold it"), gets the chip "Negation not read": the row
  says how far the record is from the stated time and never "Matches" or "Differs" (Claude review
  and overseer on #394; word lists read 13 of the overseer's 18 denials as "Matches"). So does a denial that is turned round ("no messages except ...", "did not only tell ...").
  Any words about time beside the record that Mabillon does not read ("later the next day", "17
  nights later", "two hours after his arrest at 5:40 p.m.", "... two days later") get the chip
  "Time words not read", with the words and how far the record is, and never "Matches" or
  "Differs"; "that evening", "in the evening hours of" and a call's length are not such words
  (second review of #394: a right date read "Differs", and a wrong one "Matches"). "After" with an
  event at a clock time reads no order, as beside a date. When two records differ, the nearest is
  named. A "no" after the record in another part of the sentence changes nothing; the "and" of "between A and B"
  and a comma just before the record end no clause. A row whose sentence names two records,
  one at the stated time, now names the one that is off ("Of the records the sentence names,
  the call with ... is not within 5 min of the stated time") where it said no record was. A wrong weekday stays flagged beside it. A relative
  clause that runs on to the record ("the man who two weeks later sent ...") may be the
  record's own, so its order words leave the time unclear. An order the record breaks still prints "Order
  differs". Before, any order the record did not break printed "Matches. The records the sentence
  names are in the order it states.", however far away. Why: the page review found it on case01
  (overseer check, baker/validation/overseer-checks/page-review-bugs-2026-12-25/).
  The chips now say what code knows: "At the stated time" (was "Matches"), "Not at the stated
  time" (was "Differs") and "Order or distance stated" (called "Not at the time" above), and the
  counts use the same words. Under the summary, on the screen and in the report: "Mabillon
  compares the date as written with the record. If the date belongs to another event in the
  sentence, read the row yourself." Why: in "arrested on March 1, and at trial PETROV said ..."
  the date is not the message's, and no list of words finds every such sentence (overseer's 372
  made sentences on #394).
- Where: PR #394
- Verified: tests/test_timeline_order_words.py (more than 100 made sentences on case01's paragraph 12: then,
  later, afterwards, subsequently, earlier, after that call, before that, shortly after, two
  weeks later, ten minutes later, both ways and none; the record on the stated date, 17 days
  away and 2 days before; clock times inside, 15 min and 3 h before, 20 min after; the
  overseer's arrest, shop and drive-home sentences): 0 "Matches" with a record outside the
  stated time, and the report prints each summary; the fidelity tracer's near misses (v5 ¶23,
  ¶44, ¶107, A13 ¶72 and its made sentences) are tests. The overseer's own 16 sentences give no
  "Matches" away from the stated time and no order flag on a date. Every timeline row
  of cases 01 and 03 to 06 (137 rows) is unchanged, case01's order conflict included. Timeline,
  report, screen, govdoc, zone, fidelity and demo tests pass (1,140, Python 3.12). The fidelity
  tracer read the version before this one with 0 faults on 895 made sentences and the timeline
  and report of v5, A13 and iOS 15 (372 rows); the changes after
  it (absence words, the new chip, and distances like "later that month") are traced again on the group's final head.
- Open: which order words take an object is a word list (after, before, following, prior), not a
  parse; any of them anywhere before a date reads both ways, also where the sentence plainly
  dates the message. "once" and "when" are not in the list, so "On March 1, 2026, once the car
  was moved, ..." reads as that date. The negation words are a list too: a denial with none of them ("ceased
  to text", "it is false that ...") reads as if nothing were denied. A passive absence ("No calls were received from ...") is read rightly that way. A distance is recognised only as a
  number or count word with a unit ("two weeks later") or in the wordings above. No verdict reads the timeline check. The
  citation tracer's part for the new chips and sentences (0.8.1) is in the same pull request.
  Two wordings still read wrongly on a timeline row: a denial or a delay after a title ("to Mr. Ortiz,
  but it was never delivered"), and a wait before the record ("after waiting for three hours").
- Affects: capabilities (the timeline check's rows; no verdict); customer-facing claims (the
  timeline says where a record is, never that the sentence matches it)
- Status doc: pending: in "Report version", change the report version to 0.53.0
  and add "0.53.0 the timeline's chips say where a record is (At the stated time, Not
  at the stated time, Order or distance stated), and negations and time words it does not read
  are named (dates-order)".
