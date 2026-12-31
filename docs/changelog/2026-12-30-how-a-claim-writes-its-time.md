## 2026-12-30: How a claim writes its time: its zone, open and vague times, plain ranges (V-b2)
- Changed: seven finds of the bug hunt of 2026-12-30 (I4, I5, W17, W18, W27, W29, W30), a stated zone
  that stopped the audit (8 below), and what was found on the way (9 to 11), in `core/audit/document_zone.py`
  and `core/audit/loose_time.py` (both new), claim filler 43, the checks (absence 1.4.6, caller
  1.2.7, count 1.6.9, time 1.6.10, weekday 1.2.8, nearest record 1.1.6), phone-zone hold 1.1.1,
  testability 0.6.0 and report 0.60.1.
  1. I5: a document that says "All times in this affidavit are in UTC" had its claims read in the
     phone's zone. The zone is now read, from a closed list of names and a few plain sentence
     forms. Any other sentence that names a zone, an offset or a time zone away from a clock time,
     whatever else it says ("UTC applies", "Cellebrite was set to UTC", "All times are +00:00"), and
     any other sentence whose subject is the document's times, whether or not it names a zone ("All
     times are the server's"), means the document's timed claims are not tested, and the reason
     quotes the sentence. So do two sentences that disagree. Let through is a closed list only: a
     phone or device set to the zone it is read in (never software, a report or the examiner's
     own; "The phone was set to UTC" for a phone read in New York leaves its document's times with
     no zone beside them untested), a place that
     lies in one, a zone's word inside a name ("Eastern District"), and a sentence that says no more
     than where the times are listed. Abbreviations are those the time zone database has used since
     1970, "Z" and "UT". Those that are also initials, a rank or a word (ET, CT, MT, PT, Z, UT, SGT,
     WEST, MET, EAT, CAT, CAST, WET, WIT) and a region's word alone ("Eastern") count only where a
     zone can stand. The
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
  11. Fixed after the Claude duet's reviews of e5a64ae7 and 6f09b187: the net for unread zone
     sentences fired only on words it knew, and twice passed over sentences ("Every time in this
     affidavit is in UTC", then "All times are in Z" and "The software was set to UTC"), so a true
     claim could be Contradicted. The overseer had the rule turned round: item 1 now stops
     everything that is not on the closed list. Of 50 sentences written before the new code, it
     missed 3 at first and 1 now. Of 183 written afterwards to break it, it missed 43 at first and
     2 now. Every abbreviation of the zone database is read or refused in "All
     times in this affidavit are in ..." and "The phone was set to ...". The tracer's own reader
     agrees on all of these but one, which it refuses and the tool reads. No sentence of the 13
     practice cases is read another way.
     The reason quotes the sentence and says whether it is unread, names a second zone or calls the
     times approximate; a plain form with "approximate and" is no longer read as exact times.
     The duet's review of 35c33a06 found the closed list's own gap: what the document says a phone
     was set to was let through without comparing it with the phone's recorded zone. The first fix
     (e766d817) compared it only where the sentence held a zone word the code knows, so "The phone's
     time zone was set to Chicago", "The phone was set to London" and "set to -05" still passed, and
     a true claim was Contradicted. Such a sentence is now read by its shape: set to a zone on the
     list, or to one of the eight cities (here with no "time" after it), it is compared. Set to
     anything else, or any other mention of a phone's clock, time zone or region, its document's
     times with no zone beside them are not tested. What is plainly no zone passes ("silent",
     "English", "delete messages after 30 days"), and so does "The phone's clock was correct". The
     duet's review of 9d1c448a found more wordings that passed ("DIAZ set the iPhone 12 to
     Chicago", "The phone was on COT time", "The phone defaulted to Chicago", "set to Spanish and to
     Chicago"); the rule now covers a phone's model, "burner" and "unit", "tz", letters or an offset
     before "time", more verbs, and a place after a harmless setting. No list of verbs can be
     whole, so the overseer set an end: a writer who had seen neither the code nor these sentences
     wrote 60 that tell what a phone's clock was set to and 60 harmless ones about phones, locked by
     a hash before the code ran on them (sha256 5cae652a3e37f0f93ee76bfe9788de66b620cf440bc2bc40120acbc7cc3ae0fb).
     On the first run none of the 60 is passed over, and 1 of the 60 harmless ones stops its
     document ("The auto-lock on the iPhone was set to thirty seconds"); at most 3 were allowed. The duet's
     review of a70f03c2 then found that a place name with an accent was no place to the reader
     ("The log is in Medellín time"), which is fixed, with four more plain forms ("switched over
     to", "configured the phone for", "updated its clock to" or "locked to", "reported COT time").
     A second set of 60 and 60 by another such writer (sha256
     33924c112d9c6ff4ec5eff3ccf7fd61490f02149ad424f664f3822fcd3cc6576), run once on that code: 2 of
     the 60 are passed over and 1 of the 60 harmless ones stops ("REYES set an alarm on his phone to
     wake him for the early delivery"), and still does. The two were fixed after that count, with the
     forms around them: what is said of "the times displayed" (recorded, printed, extracted, saved, seen) "on" a phone,
     and "its clock" or "it showed the time in" after a phone the sentence names.
     CodeRabbit then found, and the duet reproduced on 0c7523c0, that a sentence about the document's
     dates alone was passed over ("All dates are approximate", "All dates are local to Chicago", "All
     dates in this affidavit are the server's"), so a true claim could be Contradicted. What is said
     of all its dates, or of "the dates in this affidavit", now counts as said of its times. Of other
     dates ("the dates of the calls") only words that speak of a clock count: approximate, estimated or
     rough, local, converted, adjusted, shifted or translated, the server's, those of, as or per the
     server and, from the review of d1c8b0e2, "according to the server", the server's clock ("based
     on", "track", "follow"), "in server time" and "what the server recorded", for a closed list of
     who keeps a clock (server, phone, carrier and 33 more). Such a word does not count where the next
     word is a noun it describes ("per the service agreement", "as shown in the examiner's report";
     the review of d7863e57). It does count before "and", "or" or a comma, whatever follows, so
     "according to the carrier and bank statements" still stops the claims, though it is harmless. "All dates are in 2026", "written
     month/day/year", "listed below", "The dates of the calls were provided by the carrier" and "match
     the phone bill" stop nothing.
  Citation tracer 0.16.1 (eval/fidelity) reads a document's zone, the zones beside its times and
  the two new sentences of the checks without the tool's code.
- Where: PR #419, not merged
- Verified: 1,834 test cases in four new test files; 34 of the first 71 in `tests/test_loose_time.py` fail on the code
  before (the other 37 are neighbours that must not change). Replay of 513 practice claims, 92 of
  them with vague times (stored model answers, no model run), 2026-12-30, cloud container: no
  verdict moves, with the phone-zone question answered or not; two claims not tested before give
  another reason. The 181 signed claims: nothing moves, 0 wrong. Both run
  again on d444fb77 (2026-12-31), the same. The
  150 claims of v5, replayed by the overseer on phones imported afresh, on an earlier head: with the question answered
  nothing moves (23 decided with the examiner's accepted evidence, 14 without, 0 wrong). With it
  unanswered V005, which V-b1 made wait, is Contradicted again, rightly: its "7:52 p.m. Eastern"
  is now read as a zone.
- Open: a count at "midnight" now stays open when the two midnights of that day give different
  counts, even if one fits the claim. A range in a US zone the document states may still wait for
  the examiner's answer about the phone's zone, though the answer cannot change it. "At 21:07"
  with no zone is not read as a range. A document sentence can still be passed over
  when it is about the calls or the log, not the times, and gives the zone in words that name none
  ("9 p.m. means 9 p.m. in Raleigh", "The log is on New York hours"), when its zone stands beside a
  clock time ("Read 9:07 as 9:07 UTC wherever it appears"), or uses "ET", "PT" or "Eastern" alone in
  an odd place. A document that says "All dates
  and times are approximate" has none of its timed claims tested, a zone beside the time or not:
  each waits for the examiner, and its reason says that the document calls its times approximate.
  Reading that one sentence as "about" on each clock time is for the launch, after v6.
  The rule also stops the timed claims of a document for sentences that give no zone, and real
  affidavits hold some of them: a zone in brackets after a date with no clock time ("On June 2, 2025
  (EDT) Diaz called Reyes"); a phone set to a zone with more words after it ("The iPhone was set to
  UTC when it was seized"); letters that are also a zone ("plate CST 4411"); the times of calls
  compared with something ("The times of the calls match the toll records"); "All times relevant
  herein", "All times DIAZ called"; something harmless said of all the document's dates ("All
  dates were confirmed by the hotel", "Every date was a Friday", "Each date listed was a payday", "The dates given were
  false"); a word for who keeps a clock before "and", "or" or a comma, or meant as a person ("The dates
  of the calls are according to the carrier and bank statements", "according to the machine operator"),
  though harmless: of 2,560 such sentences with "and" or commas that the Claude duet generated, 960 stop
  on d444fb77 (2026-12-31); a capital word before "time" that is no place ("Response times",
  "a standard time trial"). With two phones, a sentence about what one was set to also stops the
  claims about the other. So does a phone set to something harmless that is not on the list ("The
  phone was set to Big Mike's plan"), or on somebody whose name is in capitals ("The phone was on DIAZ
  when he was arrested"), or its clock in a harmless sentence ("I looked at the phone's
  clock"). Passed over besides the three above: what is said of the
  dates in other words ("The dates are a day ahead of Miami", "The dates are based on the server", "The
  dates of the calls were recorded by the server", "The dates came from the server", "The dates are the
  server dates", "The dates are, according to the server, correct", "The dates are in
  server-time", "The dates follow the server", "The dates were logged by the server", "The dates reflect
  the server's records", "The date stamps are according to the server", "The dates are according to the
  server's timestamps", "The dates of the calls are according to the carrier's settings", "The dates are
  in server's time", "The dates are in server clock time") or of a keeper that is not on the
  list ("The dates are according to the camera", "what the bank recorded"); a zone in small letters
  ("The phone was on est time"), "+05 applies" and "COT applies" away from a phone's setting, and these wordings of what a phone was set to. Beside such a sentence a true claim with a time and no
  zone can read Contradicted, as on main:
  - a city in small letters: "The phone was on chicago time.", "The phone told time in chicago.",
    "The device was switched to chicago.", "It was set to chicago."
  - a city in capitals before "time": "The phone kept CHICAGO time.", "DIAZ kept the phone on CHICAGO
    time."
  - "the Chicago zone": "The phone kept the Chicago zone time."
  - "It" as the subject, but for "It was set to Chicago": "It was switched to Chicago.", "It was set
    for Denver."
  - other verbs: "The phone was running COT time.", "The phone was localized to Chicago.", "The phone
    followed Chicago.", "The phone followed the Chicago clock.", "The phone used Chicago as its
    city.", "DIAZ kept the phone on Chicago.", "Chicago was the city set on the phone."
  - a bare two-digit offset after such a verb: "The phone followed -05.", "DIAZ kept the phone on
    -05." With minutes ("-05:00") or "UTC" ("UTC-5") none of the generated ones passes, nor does a
    listed abbreviation in capitals or an IANA name.

  `tests/zone_sentences.py` holds these as STILL_PASSED_OVER, all but "the server's timestamps" and "the
  carrier's settings", and a test fails when one of them no longer passes. How often: of 120 sentences by two writers who had not seen the code, 60 at a time on
  the code of then, 2 passed over ("When the TARGET TELEPHONE was powered on, its clock showed the
  time in Denver, Colorado.", "The chat times displayed on the TARGET PHONE are local to Kansas City,
  Missouri."); both are fixed since, no new set was run. Of the Claude duet's generated phone-setting
  sentences, which lean to hard forms: 13.6% of 154,440 on 27bce441 (2026-12-31); the same set gives
  20.1% on a70f03c2 and 15.4% on 8c80a774. Its earlier set of 133,298 gave 10.7% on a70f03c2. The
  change for dates alone came after these runs; on 7,896 such sentences of our own it moves none
  (27bce441 against d444fb77, 2026-12-31).
  Of our own generated sentences about dates (nine subjects such as "the dates of the calls", 48 endings,
  written with this fix in view), measured on d444fb77 (2026-12-31), the last code of this PR: with the
  20 keepers tried from the list 900 of 8,640 pass over, 10.4%, all in five wordings ("based on the
  server", "recorded by", "came from", "the server dates" and "are, according to the server, correct");
  with ten that are not on it 3,546 of 4,320, 82.1%. The Claude duet's own set on
  d7863e57 (16 subjects, "the date stamps" among them, 57 endings, 15 keepers on the list): 2,425 of
  13,680, 17.7%.
  A count or an absence "after 9 p.m. on June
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
