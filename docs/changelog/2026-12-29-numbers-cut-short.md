## 2026-12-29: A quoted message that cuts a number short is not found (#401)
- Changed: the exhibit matcher (now 1.2.0) read "need 2" as found in "need 2.5 kilos", "500 to the
  lot" in "$500 to the lot" and "at 5" in "at 5:30", and said only that the exhibit quotes part of
  the message. Three rules now:
  1. A quote's first and last number must be the whole number in the message, with its sign,
     currency or percent sign, decimals, thousands, fraction and time. Digits joined by a dash, an
     apostrophe or a space that never breaks are one number too ("5-6 kilos", "555-1234", "5'000",
     "20 000"), and so is "2 1/2". One to three digits, a plain space and exactly three digits
     ("1 500") may be one number, so a quote may not begin or end between them, but a quote that
     holds the whole "1 500" is found. A long number may be quoted without its first or
     last groups, or its "+": a quote may begin or end between two groups of a number's digits when
     seven digits or more stand there in groups ("612 345 678" in "+34 612 345 678", "555-010-2233" in
     "1-555-010-2233"). Not in an amount that ends in 000 000, nor
     before one or two decimals.
  2. When a message holds the whole line but for a number, the line is not found by only the words
     after its colon, dash or bracket, in any message. "But for a number" means that the numbers
     differ as written, after spacing and quotation marks: "owe him 500: call now" beside "owe him
     -500: call now", "3) call me now" beside "4) call me now", "1,500" beside "1500". The time and
     date of a printed label are never compared. A number that opens the line with a mark behind
     it, a list's or an exhibit's own ("2) call me", "1. call me"), stands only against a number
     that has the same mark behind it (not a full stop), or opens a line of the message with any
     such mark: not
     against "after 5 call me" or "5 call me". One of seven digits or more is the sender's number,
     printed in front, and stands against none.
  3. A line is found by its last words only in messages that have no other number right in front
     of them, on the same line with no word between: "2) call me" is found in "call me" and not in
     "at 7, call me", and "500 - call me now" not in "he owes 500.50: call me now". Only that
     message is left out, and it is shown as holding other symbols or numbers. The time and date of
     a printed label and a sender's phone number are not compared.
  Such a line counts as not located. The exhibit's own section now shows, under "Not found", the
  messages that hold the same words with other symbols or numbers, as the Selection audit already
  said; the request letter still lists the line as not located. On Quoted messages, a document's
  quote with a label ("Petrov: 500 to the lot") whose words are only in a message with another
  number says so. Of a record that writes two texts, each is read for its own numbers.
- Where: PR #401
- Verified: `tests/test_page_faults.py` (73 cut numbers, 70 whole ones, 17 for numbers with a
  space, 16 long numbers without their first groups in 4 places each, 3 without their last, 10 cuts
  that stay refused, 3 for words said twice, 16 for a list's number, 12 for a number right in front
  and 9,600 pairs of 6 fronts, 80 pairs of marks and 5 numbers, 102 and 33 lines with another number, and
  every one of 6 fronts, 8 marks and 26 numbers against each other, about 30,000 pairs, none left
  out), `tests/test_quote_pages.py`, and the exhibit, selection and report tests.
  Against main 72657b19, 2026-12-30, one cloud container:
  - 556,296 quotes of made-up messages with phone numbers of 54 countries, amounts, and numbered
    lines beside messages that open with a count, whole and from or up to each group. What main
    finds and this does not is of these kinds: fewer than seven digits of a number are left
    (87,789); a list's number beside a message with another one and a mark (2,106); an amount that
    ends in 000 000 (805); a currency sign, a clock, an apostrophe or decimals cut (707).
  - 1,017 messages of the v5 pair, Android 13 and iOS 15, whole behind printed labels: each found
    or not as on main. The same behind each of 8 labels ("3) ", "1) ", "1. ", "14: ",
    "Exhibit 12 - ", a name with a date and time, a phone number, none), 22,856 lines: none lost,
    none gained.
  - Speed, main in brackets: a 400-line exhibit over 2,500 messages that differ only in a number is
    added in 1.8 s (1.3 s), and all its lines are looked up for its page in 9.5 s (8.0 s); lines of
    up to 20,000 characters full of numbers in 2.0 s or less (1.7 s); a line of 20 labels that
    2,000 messages hold with another number in 1 to 2 s (0.02 s), one of 20 dashes in 1.1 s
    (0.8 s). Six tests are timed.
  Citation tracer 0.12.1 reads the rules with its own code. On where a quote cuts a number the two
  agree in 600,000 random cuts; on what is found they differ in 70 of 17,423 random lines made to be
  hard. Its last full runs over the public phones (0 mismatches, 1,272 pages) were drawn at
  0dda2df8, before these rules took this form.
- Open: these are other numbers now, so the line is not found by its last words where a message
  holds the other form: "1,500" and "1500", "5 €" and "€5", "8.30" and "8:30", "500к" and "500k". A
  numbered line or an exhibit's number counts as the line's own: "3) call me now" is not found
  where a message says "4) call me now", nor "Exhibit 12 - call me" where one says "Exhibit 5 -
  call me", nor "2) call me" where one says "after 5) call me". "2) kids are asleep" is not found
  in "3 kids are asleep", which main finds; the message is shown. Still found by its last words,
  with the note that the words in front were not compared: a line whose front differs by more than
  a number ("owe her 500: call now" beside "owe him 500: call now"), a line with a number that the
  message lacks or the reverse ("owe him 500: call now" beside "owe him: call now"). "1 500" may
  also be two numbers: "table 5" and "200 people" are not found in "table 5 200 people", and the
  message is shown. As on main, numbers side by side in any other way are read as two at the start
  or end of a quote: "6 kilos" is found in "5 - 6 kilos" and in "5 6 kilos", "500" in "5 - 500", "-
  500" and "#500", but fewer than seven digits of a phone number are not found alone ("345 678" in
  "+34 612 345 678"), nor is one with a bracket in front that the message writes behind a country
  code ("call (916) 123-45-67" in "call +7 (916) 123-45-67"), as its front differs. An amount in
  the billions that is not round is found without its first group, as on main. Also found as on
  main, from a review of this change: a short number cut beside a phone number or a date ("call
  555-010-2233 5" in "call 555-010-2233 5-6 pm"; with a comma between, the Selection audit calls it
  other punctuation), one side of a range of amounts of seven digits or more, seven digits up to a
  decimal point with three decimals or more or from behind one, and the last words of a line that
  opens with an amount of seven digits or more ("$1500000: call me now", read as a sender's number)
  or with a number and a full stop ("500. Call me now: bring it"). Counting only the digits of the
  number that is cut would close the first, but lost 43,000 more of the made-up phone quotes. After
  a word of time a fraction may be a date, so "at 8" is still found in "at 8 1/2" (not in "at 8 1/2
  hours"). "€ 5" beside "€5" still reads as another symbol. A line that many messages hold with
  another number takes longer to look up than on main, as above. Two numbers with only a full stop
  or a comma between them can be read as one ("5-6.2 of us"). Decimals joined by a slash ("2,5/3,5
  kilos") and a range like a phone number before a fraction ("100-1200 1/2 kilos") are read as two,
  as before. An exhibit added before this change asks to be searched again once. A dash typed
  against a number ("tmrw -5 at the lot") is read as a minus sign, except before a clock time and
  in a list. As before, these are read as two numbers or none: a dashed amount with one decimal
  ("900-1200.5"), a range with a tilde ("5~6 kilos"), a time with an unusual colon ("5∶30"), a
  middle dot for a decimal point ("2·5 kilos") and a currency in letters typed against the number
  ("Rs.500").
- Affects: capabilities, performance, customer-facing claims (fewer lines count as found; none is new)
- Status doc: pending: "Report version": 0.56.0 (#401), under an exhibit's line that is not found,
  the messages that hold the same words with other symbols or numbers are shown. The Context
  Restore entry: matcher 1.2.0 (#401), a quote that cuts a number of the message short, or a line
  that some message holds whole but for a number, is not found
