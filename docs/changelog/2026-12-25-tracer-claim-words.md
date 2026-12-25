## 2026-12-25: The citation tracer reads an untested claim's words and the new draft request (0.6.0)
- Changed: open PRs print things the tracer did not know, and it stops on what it does not know.
  #377 adds a fold, "What Mabillon picked out of this claim", to the page of a claim Mabillon could
  not test. It is worked out when the page is opened and stored nowhere, so the tracer reads it
  against the claim's text by rules of its own (`eval/fidelity/read_claim_words.py`, new): every
  part is the claim's words, letter for letter, in its order and once; quotation marks stand only
  where the claim quotes; what is listed as a name, number, date, time or app is one; and every
  word of the claim is in one of the two lists, or is one that says nothing by itself. Once one
  page of a case has the fold, every untested claim's page must.
  #389 rewrites the draft request for the full extraction (1.2.0): the tracer reads 1.1.0 and
  1.2.0, each only in its own words, and works out again what 1.2.0 says of each file (an
  examiner's report, or one that does not state its coverage).
  #364 says more of the service a message was stored as: the note on an app that holds iMessages
  and SMS together, and five lines on what an import could not read, one of them reworded. The
  tracer reads a report worded all in the old way or all in the new.
  A check's detail and an alternative explanation now say "(printed 1706799845 (UTC epoch
  seconds))" on a LEAPP import (this PR's other entry); the tracer requires it.
  CodeRabbit's 17 notes on the tracer in #388 are fixed. A wrong page could pass where a link
  opened a claim whose id only starts the same, a person's section stood twice in place of
  another's, the appendix was gone, an item's label opened another item, or a lead named a record
  on the app it was said to be outside of, a word from another conversation, or a name that does
  share a part. A right page could fail on a file name with a space, a quote with words left out,
  a changed quiet-stretch setting, a phone with no zone, or a report with two lists of the names
  that hold a word Mabillon never prints.
  A time said in words ("half past nine", "ten minutes before noon") is read as a time, which the
  first list must hold, as are a date in figures, "2130 hrs", midnight and noon (Grok review).
- Where: PR #392
- Verified: free replays and drawings of the public development cases, $0, cloud container.
  2026-12-24, #377 at 1da60810: 0 mismatches on 1,463 pages, 188 of them with the fold; 7,357 of
  7,364 errors planted in the folds caught; 6 of the 7 missed moved a saved contact's name or a
  vague word ("text", "April") to the second list, 1 cut short a word that another part still
  lists. 2026-12-25, v5's two phones imported again with the new note: 0 on 448 pages; the same three
  phones on #364 at 3b176cfc: 0 on 1,212 pages. #388 at 59812cd7, all
  three phones imported again: 0 on 1,408 pages, but for 2 lines that wait for the new note.
- Open: no case holds a number given by its last four digits. Which names of a claim the product
  finds is its own choice: one it misses must stand in the second list, and does. The tracer still
  refuses a case that holds an exhibit; reading one comes after #389.
- Affects: none (evaluation only)
- Status doc: pending: in the header's "Verified on" list and in the version list, "citation tracer
  0.5.1" becomes "citation tracer 0.6.0", with this PR's number added after #388.
