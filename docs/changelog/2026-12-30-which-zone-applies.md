## 2026-12-30: Which time zone a phone's times are read in, six finds fixed (V-b1)
- Changed: six finds of the bug hunt of 2026-12-30 (I6, I18, I32, I40, P6, W28), in
  `core/zones.py`, the phone-zone hold 1.1.0, leapp 0.4.7, ufdr 0.5.6, axiom 0.4.6 and report 0.60.0.
  1. I6: a LEAPP phone's own zone records covered every day between the first and the last, even
     months apart, so a result another zone would change was used without the examiner's answer.
     Covered now means a dated zone record at most a day before the window starts, one at most a
     day after it ends, and no part of the window longer than 25 hours (the longest calendar day)
     without one. Records dated before 2000 are dropped, and a phone answered "No" or "I don't
     know" is never covered. This also closes what the review of #407 found: one zone record
     dated 1970 or 2099 let results of years without a record stand. This only moves results to
     waiting. The import keeps when the phone recorded its zone (`zone_stretches`). A case
     imported before leapp 0.4.7 knows only the first and last record of each zone and table, so
     more of its results wait until the file is imported again.
  2. W28: a claim that writes its own zone right after its time never waits, also when the words
     the model copied leave the zone out. Where the claim holds those words more than once, it
     still waits unless a zone follows each of them.
  3. I18: a UFDR or AXIOM file that states two different zones for its phone stored the first and
     dropped the second unsaid. It now sets neither, lists both under the import's items to review,
     and the phone is read like one that changed zone. Two names of one clock ("UTC" and
     "Etc/UTC") are one zone.
  4. I32: a zone stated in words Mabillon does not read ("(UTC-05:00) Indiana (East)") gave no line
     and no field, so the phone's timed claims could never be tested. It is now an item to review,
     the examiner can give the zone, and the report and the activity log print the file's words
     beside it. Once it is given, the item is gone. A zone text that names a folder of the zone list ("America") is read as no zone by
     the import, the zone question and the Timeline. The checks and the claim filler still stop on
     it, as before; V-b2 fixes them.
  5. I40: the Timeline and the quiet stretches compared a phone with the document's times after the
     examiner answered that it was in another zone. It is no longer compared, and both say so, in the
     report too; a count of records near a stated time names only the phones compared. Its records
     keep the clock every other page shows. A comparison that rests on the file's word
     alone says that nobody has confirmed the phone kept that zone, unless the phone's own zone
     records cover the date.
  6. P6: a zone the examiner gave before entries named a file was read for the next phone that
     took the same id. An entry now names its file; an older one counts only when it was made after
     the phone's file was imported.
  Citation tracer 0.16.0 (eval/fidelity) works out each of these again without the tool's code:
  the covered windows, the answers, both import lines and their count, the notes on the Timeline
  and the quiet stretches, and the report's line on a given zone.
- Where: PR #412, not merged
- Verified: 70 new test cases, 20 of them for five points of this PR's own code review; 24 of the first 31 in `tests/test_phone_zone_finds.py` fail on the code
  before (the other 7 are neighbours that must not change). Replay of 663 practice claims (stored
  model answers, no model run), both LEAPP phone pairs imported fresh by each build, 2026-12-30,
  cloud container: with the question answered nothing moves (0 wrong). With it unanswered 7 more
  claims wait: V005, V007, V008, V028, V032, V033 and V072. Three of them were right Contradicted
  (V005, V007, V033) and wait until the examiner answers the question; each stands where the phone
  recorded no zone for more than a day. The same 7 wait whether or not a gap inside the window
  counts. The 181 signed claims: nothing moves, 0 wrong. A second implementation of the hold
  (`eval/zone_hold_signed.py`) agrees on every result of 400 made-up logs.
- Open: a real AXIOM export, and a UFDR of two extractions, have not been seen; both shapes are made
  up from the formats' descriptions. An Excel or PDF report that states two zones is not covered
  here. The Timeline still shows a stated night between two dates as before. A phone whose zone text
  is "America" still stops an audit until the examiner gives a zone, as on main (item 4). A UFDR that
  states one zone under `DeviceInfoTimeZone` and another under `TimeZone` is read by the first name
  alone; no such file has been seen.
- Affects: capabilities (more results wait for the examiner's answer; a phone whose zone words are
  not read can be used), customer-facing claims (none changed)
- Status doc: pending: in "Phone time zone", replace the sentence on a LEAPP phone whose zone
  records span the window with "a LEAPP phone's own zone records cover a claim's window only when
  one stands within a day of each end and no more than 25 hours of the window in a row lack one"; add
  "a file that states two zones for a phone sets none and lists both" and "a zone in words Mabillon does not read can be
  given by the examiner"; add to the Timeline row "a phone the examiner said was in another zone is
  not compared"; set report 0.60.0, zone hold 1.1.0, leapp 0.4.7, ufdr 0.5.6, axiom 0.4.6, citation
  tracer 0.16.0.
