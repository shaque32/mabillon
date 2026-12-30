## 2026-12-29: A quoted message that cuts a number short is not found (#401)
- Changed: the exhibit matcher (now 1.2.0) read "need 2" as found in "need 2.5 kilos", "500 to the
  lot" in "$500 to the lot" and "at 5" in "at 5:30", and said only that the exhibit quotes part of
  the message. Two rules now:
  1. A quote's first and last number must be the whole number in the message, with its sign,
     currency or percent sign, decimals, thousands, fraction and time. Digits joined by a dash, an
     apostrophe or a space that never breaks are one number too ("5-6 kilos", "555-1234", "5'000",
     "20 000"), and so is "2 1/2".
  2. When a message holds the whole line but for a number, the line is not found by only the words
     after its colon, dash or bracket, in any message. "But for a number" means that the numbers
     differ as written, after spacing and quotation marks: "owe him 500: call now" beside "owe him
     -500: call now", "3) call me now" beside "4) call me now", "1,500" beside "1500". The time and
     date of a printed label are never compared.
  Such a line counts as not located. The exhibit's own section now shows, under "Not found", the
  messages that hold the same words with other symbols or numbers, as the Selection audit already
  said; the request letter still lists the line as not located. On Quoted messages, a document's
  quote with a label ("Petrov: 500 to the lot") whose words are only in a message with another
  number says so. Of a record that writes two texts, each is read for its own numbers.
- Where: PR #401
- Verified: `tests/test_page_faults.py` (73 cut numbers, 72 whole ones, 86 and 33 lines with
  another number, and every one of 6 fronts, 8 marks and 26 numbers against each other, about
  30,000 pairs), `tests/test_quote_pages.py`, and the exhibit, selection and report tests. In a
  cloud container, 2026-12-30: a 2,000-line exhibit is added in 5.9 s, and a line of 20 dashes is
  searched for in 2,000 messages in 3 s; both have a timed test. 1,017 messages of the v5 pair,
  Android 13 and iOS 15, whole behind printed labels, 2026-12-30: each found or not as on main
  72657b19. The same messages behind each of 7 labels, 19,999 lines: 36 found on main are not found
  now, 23 of them real labels, all of texts that a message holds twice with two numbers ("Cash App:
  ... sent you $10. ... Cash App: ... sent you $5"), and 13 of lines behind "1. ". Citation tracer
  0.12.1 reads both rules with its own code and agrees with the matcher on what is found in 88,000
  random lines; on 10 of them it differs on which near message is named. Its last full runs over
  the public phones (0 mismatches, 1,272 pages) were drawn at 0dda2df8, before the second rule took
  this form.
- Open: these are other numbers now, so the line is not found by its last words where a message
  holds the other form: "1,500" and "1500", "5 €" and "€5", "8.30" and "8:30", "500к" and "500k".
  A numbered line or an exhibit's number counts as the line's own: "3) call me now" is not found
  where a message says "4) call me now", nor "Exhibit 12 - call me" where one says "Exhibit 5 -
  call me". Still found by its last words, with the note that the words in front were not compared:
  a line whose front differs by more than a number ("owe her 500: call now" beside "owe him 500:
  call now"), a line with a number that the message lacks or the reverse ("owe him 500: call now"
  beside "owe him: call now"). "500: call me now" is still found inside "1 500: call me now": a
  number with an ordinary space in it ("20 000") and a range with spaces around its dash ("5 - 6
  kilos") are read as two numbers at the start or end of a quote. After a word of time a fraction
  may be a date, so "at 8" is still found in "at 8 1/2" (not in "at 8 1/2 hours"). "€ 5" beside "€5"
  still reads as another symbol. Two numbers with only a full stop or a comma between them can be
  read as one ("5-6.2 of us"). Decimals joined by a slash ("2,5/3,5 kilos") and a range like a phone
  number before a fraction ("100-1200 1/2 kilos") are read as two, as before. An exhibit added
  before this change asks to be searched again once. A dash typed against a number ("tmrw -5 at the
  lot") is read as a minus sign, except before a clock time and in a list. As before, these are read
  as two numbers or none: a dashed amount with one decimal ("900-1200.5"), a range with a tilde
  ("5~6 kilos"), a time with an unusual colon ("5∶30"), a middle dot for a decimal point ("2·5
  kilos") and a currency in letters typed against the number ("Rs.500").
- Affects: capabilities, performance, customer-facing claims (fewer lines count as found; none is new)
- Status doc: pending: "Report version": 0.56.0 (#401), under an exhibit's line that is not found,
  the messages that hold the same words with other symbols or numbers are shown. The Context
  Restore entry: matcher 1.2.0 (#401), a quote that cuts a number of the message short, or a line
  that some message holds whole but for a number, is not found
