## 2026-12-25: The claim-reading changes joined, with the faults found in review fixed (#396)
- Changed: #383, #384, #385 and the quote-end marks are one pull request, on top of #388. Two code
  reviews, three fresh reviewers and two generators of made-up documents and claims, written by
  agents who had not seen the fixes, found faults in them. Fixed, each with a test:
  - Days (the call is switched off, see below): a day is taken from an earlier paragraph only when
    each word that could speak of time or doubt is on a closed list (`core/claims/day_words.py`), no
    nearer paragraph tells of the same record on another day, and no length or reply crosses
    midnight. Table rows are found only by their printed number.
  - Facts of another record: a date, time, length, count or number that the paragraph says of another
    record, of another row of a table, or only inside a quoted message is marked on Set up, and
    "Accept all" leaves the claim. So is a lost or added "not", "only", bound or "once".
  - Right claims kept: "Table 2 lists ..." is marked, not dropped; so is an app spelled another way
    ("Face Time"). An app name or word parted at a line's end is read whole. A quote between double
    primes that ends in a digit, and "Items 01 and 03" of "Items 01 through 03", are kept (both
    were lost in #388). An account, address or file parted at a line's end keeps its hyphen.
  - Reader: no crash on a page without text after footnotes; body text, table rows, list items
    and quoted messages at the foot of a page stay in the body; Roman and bracketed page numbers are
    page numbers; a nested list does not take the document's paragraph numbers, and a number that
    stands twice says so on the claim page and in the report (report 0.54.0).
  - Each paid answer is stored as it comes, so a proposal that stops goes on without paying again.
    The re-test tool gets `--resume`; its spend cap counts every send at the product's 600 seconds,
    and two runs cannot share one cap.
  - Found late, in a review of #385 that nobody had read (five faults that block): a claim could take an
    account, phone label, app or count from a sentence sent only for its day; a day that also stands
    in the quoted message hid that it came from an earlier paragraph; a claim could add a year its
    paragraph never gives the day; "Item 2 may have called" read as May 2. Each is now marked or not
    read. The fifth, "starting March 5" and its like, was already refused. "2400 hours" and later is
    read as no time, and `verify-bundle` uses only the last proposal's type changes.
  - A word the document breaks across a line ("lena-" / "ost") is marked in a claim in any form,
    unless that form also stands whole in the document or it is built like a plain English word
    and no account, profile or app is named near it. "Accept all" leaves the claim.
  - A claim that puts a quoted message in its own words is marked with the message ("he sent the
    money", "he paid" or "his payment" of "I did not send the money" had no mark), and a "not" or "if" it lost is named. So is a
    lost "planned to", "tried to", "allegedly", "would", "if" or "unless" outside quotes.
  - From the last review: phones, SIM cards and other devices that people sent, received or exchanged
    are no record, so "exchanged 14 messages and phones" (it kept a type that checks alone can
    settle) becomes an event. A count or an absence that lost its day or month, and a sentence that
    opens with "If" or "Unless" told as a fact, are marked. "2130-2245 hours" is no date. A stamp
    no longer hides that a paragraph may go on from the page before. A claim that says the opposite
    of a quoted message ("ROSS was there" of "I was not there") is marked. Locking an encrypted case
    empties what the claim reading kept in memory. A claim whose text and type both changed after
    the audit says so.
  - From the code review of the whole change: a rate, an average or an exclusion lost from a count
    ("45 messages a day"), a "whether" or "believed to have" told as a fact, and one of "REYES or
    LUNA" are marked. The day of a warrant, a seizure or an interview is not taken as the day of a
    call. A table right under its paragraph is no longer taken for half a sentence and left unsent.
  - From a second one: a range told as one of its ends, "before 9:05"
    told as 9:05, and the hours, the app or the kind of call lost from a count or an absence are
    marked. A cited table row comes with the table's column names.
  - The days call is SWITCHED OFF in the app (`ON` in `core/claims/days.py`). Ten reviews in a row
    each found a rare new way to a wrong day near midnight. The rule in the code now takes a day only
    when no length of time is told since the date and every time stands in the order it is told,
    and within six hours of a midnight only when each sentence gives its own time. It takes 24 of 139
    right days on two sets of realistic passages (124 when #396 was opened), 0 wrong of 394 that must
    give none, and a review still found wrong days by daylight ("VANN went to bed" between a call at
    3:10 p.m. and a text with no time). A list of what may stand between, which has no such gap,
    takes 0 of 139. So the call would cost money and add nothing. A claim whose paragraph writes no
    date gets none, and Set up says so and shows the last date before it.
  - From the same reviews: a number that may be a date ("7/11") is shown as such. A day written
    "9MAR2026" counts. A claim that tells "5/7/2026" as May 7, or "a WA message" as WhatsApp, is no
    longer dropped (the second is marked). A table or heading after a paragraph with no full stop is
    sent, and so is that paragraph's last sentence. A row on a table's later page comes without the
    end of the row before it. Set up no longer says "no date" beside "5-7-2026", nor marks a count
    for a limit of another clause.
- Where: PR #396
- Verified: made-up cases on seeds no fixer had seen, main at 55df6292 against this branch. 2,000
  PDFs: documents with a crash, lost text, text in a footnote, a merged or missing paragraph, or a
  header inside a paragraph 557 on main, 3 here. After the last fixes, 1,400 more PDFs: 0 crashes,
  no text lost, 4 such documents, all but one noted on the claim page. With the days call on, 10,080
  claims, days and table rows (main has no day step): 0 crashes, 0 days wrong by the document's
  words, 1,720 of 1,911 days found, 0 wrong rows, 0 of 2,160 planted errors unmarked, 0 of 2,000
  faithful claims marked or dropped. 92 days were wrong only by meaning (another person's event);
  there the model decides, not this code, and the examiner sees every day taken. On the final code
  with #394 in it, two more new seeds of claims (10,080): 0 in every row that must be 0, 50 days
  wrong only by meaning. Right days taken: about 9 of 100, all of them without a length of time
  (1,720 of 1,922 before the simple rule). One seed of PDFs (500): none lost, merged or moved text
  without a note. 20,000 cases told over a midnight, some with times that lack a.m. or p.m.: 0 wrong
  days, 374 of 9,457 right days taken; most tell a length or stand in the evening. An earlier seed
  left one of 2,160 planted errors unmarked: 0826 told as "2026 hours" in a paragraph of the year
  2026. 2,900 whole proposals on made-up PDFs with lines of digits, signs and phone numbers put in
  every place, and a scripted model: 0 crashes. The fixers knew the shapes from other seeds, so
  these are no pass rates on real documents. Replay of 1,842 stored proposals: 0 dropped; of 1,026
  older ones, 96 lose or change a limit against 57 before the rules on reworded messages and lost
  days. Cloud container, 2026-12-25 to 2026-12-29. No model was run.
- Open: a claim from a paragraph with no date has none until the examiner adds it. Next, after v6:
  where a day is unclear, Set up asks about it beside the claim and takes it only when the examiner says so.
  The texts Arsh approved for the days call (Fast on Set up, `docs/SECURITY_PRIVACY.md`) say the whole
  document is sent once; with the call off it is not. New wording waits for Arsh.
  A document set with many words broken across lines gets many such marks, plain words among
  them. Swapped people, "respectively" lists and
  a table whose date stands only in its heading are not marked. Paragraphs with no number and
  hardly any space between them are joined without a note, as on main. A long log reads about five
  times slower than on main (8 seconds for 421 pages).
- Affects: capabilities (claim proposal, Set up, the affidavit reader). No verdict path. Privacy:
  as in the entry for #385.
- Status doc: pending: in the claim proposal entry add "Set up marks a word the document breaks across a line, and a date, time, length, count or
  number that the paragraph gives for another record or only inside a quoted message, and a stopped
  proposal goes on without paying again (#396)".
