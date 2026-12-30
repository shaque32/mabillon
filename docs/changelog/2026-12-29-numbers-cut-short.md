## 2026-12-29: A quoted message that cuts a number short is not found (#401)
- Changed: the exhibit matcher (now 1.2.0) read "need 2" as found in "need 2.5 kilos", "500 to the
  lot" in "$500 to the lot" and "at 5" in "at 5:30", and said only that the exhibit quotes part of
  the message. A quote's first and last number must now be the whole number in the message, with its
  sign, currency or percent sign, decimals, thousands, fraction and time. Digits joined by a dash,
  an apostrophe or a space that never breaks are one number too ("5-6 kilos", "555-1234", "5'000",
  "20 000"), and so is "2 1/2". Such a line counts as not located. The exhibit's own section now
  shows, under "Not found", the messages that hold the same words with other symbols or numbers, as
  the Selection audit already said; the request letter still lists the line as not located. A line
  is no longer found by only the words after a colon, dash or bracket when some message holds the
  whole line but for a number: one it cuts short ("owe him 500: call now" beside "owe him 500.50:
  call now"), or another one, or another currency, in front of that mark ("$500 for the car: call me
  now" beside "€500 for the car: call me now"). A sign, a percent sign and the marks inside a number
  make it another one ("-500", "50%" and "5.50" beside "500", "50" and "550"); the same number set
  differently does not ("1,500" and "1500", "5.50" and "5,50"), nor does the time or date of a
  printed label. On Quoted messages, a document's quote with a label
  ("Petrov: 500 to the lot") whose words are only in a message with another number says so. Of a
  record that writes two texts, each is read for its own numbers. Matcher 1.2.0, report 0.56.0.
- Where: PR #401
- Verified: `tests/test_page_faults.py` (73 cut numbers, 69 whole ones, 83 lines with another number
  before a colon, dash or bracket, 9 with a printed label, 23 for what makes a number another one), `tests/test_quote_pages.py`, and the
  exhibit, selection and report tests. A 2,000-line exhibit is added in 8 s in a cloud container (6 s before this change; an earlier
  commit of this PR took 265 s), and a line of 20 dashes is searched for in 2,000 messages in 3 s;
  both have a timed test. Citation tracer 0.12.0, 2026-12-30: 0 mismatches on four runs
  over the v5 pair, Android 13 and iOS 15, 1,272 pages, 7 made-up exhibits each, drawn at 0dda2df8;
  b5add075 changes one number form that none of their texts holds. 1,017 messages of the v5 pair,
  Android 13 and iOS 15, whole behind printed labels, 2026-12-30: each found or not as on main
  72657b19. Tracer 0.12.1 reads the rule for a line with another number with its own code, and
  agrees on 32,000 random lines; the runs above were not drawn again with it.
- Open: a line whose words before a colon or dash differ from the message's by more than a number is
  still found by the words after it, with the note that the words in front were not compared, as
  before. So is a numbered line: "3) call now" beside "4) call now", and a line whose label holds a number:
  "Exhibit 12 - call me" is found by "call me" wherever no message says "Exhibit 5 - call me", and
  not found where one does. A range with spaces around its
  dash ("5 - 6 kilos") and a number with an ordinary space in it ("20 000") are still read as two
  numbers. After a word of time a fraction may be a date, so "at 8" is still found in "at 8 1/2"
  (not in "at 8 1/2 hours"). "€ 5" beside "€5" still reads as another symbol. Two numbers with only
  a full stop or a comma between them can be read as one ("5-6.2 of us"). Decimals joined by a slash
  ("2,5/3,5 kilos") and a range like a phone number before a fraction ("100-1200 1/2 kilos") are
  read as two, as before. An exhibit added before this change asks to be searched again once. A line
  the exhibit prints with a time after it is compared with that time for other symbols, so its near
  message is not shown. A dash typed against a number ("tmrw -5 at the lot") is read as a minus
  sign, except before a clock time and in a list. As before, these are read as two numbers or none:
  a dashed amount with one decimal ("900-1200.5"), a range with a tilde ("5~6 kilos"), a time with
  an unusual colon ("5∶30"), a middle dot for a decimal point ("2·5 kilos") and a currency in
  letters typed against the number ("Rs.500").
- Affects: capabilities, performance, customer-facing claims (fewer lines count as found; none is new)
- Status doc: no change
