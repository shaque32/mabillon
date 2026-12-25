## 2026-12-25: Five things the screen, the report and the request letter could say untruly (#389)
- Changed: five faults from the page review.
  1. An exhibit typed as a phone shows it (a name and time above the words, or a time after them)
     read "0 of 2 quoted messages found", and the draft letter repeated it. The matcher (1.1.0)
     sets such a name and time aside; a line that is only a name in the case, a time, or one word
     beside them is listed but not counted; and the Exhibits page, the report, the Selection audit
     and the letter use one count. An exhibit added before any phone file reads "Not searched yet",
     and one to be searched again shows no count. Where the text beside a match may belong to the
     message ("meet me at 8:03 PM" against "meet me at"), the count and the match say so.
  2. The request letter (1.2.0) said the evidence "consists of" the files it lists, called a file
     of unknown coverage an examiner's selection, asked again for what was already produced, and
     counted exhibits whose search was out of date. With no phone file in the case, its page said
     every source is a full extraction. It now says only what the case shows.
  3. "No other thread shares these participants' identifiers" was shown beside a thread on another
     phone that shares one. The line now says what counts as related and what is not listed.
  4. Opening a case whose `case.db` was gone made an empty one in its place and then said the case
     was changed outside Mabillon. `connect_existing` (`core/db.py`) refuses; the screen closes the
     case and says where the file should be. An encrypted case closed this way is locked, and a
     recovery key not yet written down is shown again when the case is back.
  5. The page after an unexpected error said nothing in the case had changed, which it cannot know.
     It now says to check whether the last step was saved.
- Also fixed, both older and found by the citation tracer:
  - A quoted line that differs from a message only in punctuation read "Not found in the messages
    searched", and the letter counted it as not located, while the Selection audit said the same
    words were in a message. All three now read one lookup: the line is not found word for word,
    the message is named, and the letter leaves the line out and tells counsel so.
    Where the exhibit prints words or a time beside a quote that were not compared, a note in the
    letter tells counsel, by exhibit, to ask for them too if they are part of the message.
    Another note says, by exhibit, how many parts are not counted as quoted messages, because a
    short message ("Meet 7:30?") reads like a printed label. The Selection audit says of such a
    part that messages hold words from it, no longer that they "are just these words".
  - Related threads printed a person's internal id ("person:subject-2"); they print the name.
    Only punctuation may differ: a line whose emoji, currency or number differs ("$500" and
    "€500", "2.5" and "2, 5") is counted as not located, and the Selection audit says a message
    holds the same words "with other symbols or numbers".
  - An exhibit an examiner named with a word Mabillon never prints ("Deleted messages") made its
    own page fail and could refuse the whole report. It now prints by the rule of
    `core/report/record_names.py`: "[exhibit name 1]" in a sentence, with the name listed under it.
    A claim id holding such a word is refused when it is typed, since every page calls a claim by
    its id. A file so named no longer stops the line saying it is not a full extraction. A
    backup saved to a folder so named, and a missing case so named, no longer end in an error page.
  - Once an examiner linked a phone's owner to a person, every thread on the phone was listed as
    related, and one account with its person counted as two shared identifiers. Neither holds now.
  - "Found in 25 messages. Each is shown" was printed when more held the text; it says how many are
    shown and how many were found.
  - A single word of a contact's name in front of a quote ("gym:" for "Jake gym") was taken for a
    sender with no warning; part of a name now counts only where both write it with a capital.
- Where: PR #389
- Verified: tests/test_typed_words.py (11 names typed in 20 forms, 4 as a removal
  reason and a backup folder: no page, report, letter or bundle refused); tests/test_page_faults.py
  (each fault, on synthetic data; 600 generated lines read the
  same in the exhibit's section, the Selection audit and the letter).
- Open: a contact's name that the case does not hold, alone on its line, still counts as a quoted
  message not found. An exhibit added before this change asks to be searched again once.
  Known limit: a claim whose id already holds one of the words, typed before this change, still
  stops its pages and the report. No pilot case exists yet.
- Affects: capabilities (exhibit matching); customer-facing claims: none. No verdict reads any of it.
- Status doc: pending: in the versions list, Context Restore matcher 1.1.0 and request letter 1.2.0
  (#389), and the report version of this PR; in the Context Restore line, add "a name and time
  printed beside a message are set aside and not counted (#389)".
