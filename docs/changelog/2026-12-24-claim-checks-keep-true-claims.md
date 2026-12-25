## 2026-12-24: Claim checks keep true claims, and Set up names what a proposal left out (#379)
- Changed: the claim-extraction re-test of 2026-12-24 failed, and 19 of the 20 gold claims missing
  in its first pass were true claims our own checks had dropped ("According" and "Among" read as
  names, "iMessage" against "iMessages", a full stop inside a closing quote mark where the
  affidavit has a comma). Now:
  - A capitalised word, number, date or time the paragraph does not write no longer drops a claim.
    Set up marks the claim with it ("Signal" is not in this paragraph as written), and Accept all
    leaves the claim to the examiner. Handles, accounts, files, labels ("Phone C") and digits found
    nowhere in the paragraph still drop it, and accounts, files, labels, dates and times are now
    read whole ("@lena" is not written by "@lena.ost", nor "9:05 a.m." by "9:05 p.m.").
  - A claim that opens "Table 2 lists" or "Table 2 sets out" is never dropped as a table's title: it
    can say who called whom and when. Set up marks it as pointing to the table, and Accept all
    leaves it to the examiner. An app name the paragraph spells another way ("Face Time", "FB
    Messenger") no longer drops a claim either: it is marked.
  - "Not covered", under the claims on Set up, names each paragraph where a proposal was left out
    and why, each paragraph the model did not read, and each sentence that no proposed claim came
    from. A part of a sentence is named only when a number, a "not" or an "only" in it is in no
    claim, or at least two of its telling words and half of them are: one lost word ("outgoing")
    is not named. Before, the app gave one total and pointed to the audit log.
  - Sentence splitting no longer ends a sentence at "Feb. 20" or "Det. Smith". The report's
    Timeline prints that sentence, so it is report 0.48.0, one number
    for the pull requests that merged with it: a bundle made by an older build is told apart by its version.
- Where: PR #379
- Verified: replay of stored model answers, no new model calls. In the re-test's two passes the old
  checks dropped 37 of 816 proposals; 21 come through and 16 are still dropped, each for a full stop
  or comma inside a closing quote mark. Those 16 are the only ones dropped of the 1,842 stored
  proposals (these two passes, the 2026-12-15 runs, x4a, x4b); 4 are marked. 415,248 planted fakes
  in 1,362 shapes (names, handles, files, labels, numbers, dates, quotes): 0 come through
  unmarked. The rules were written against these same documents and shapes, so this shows no
  regression, not a pass rate on new documents. Full tests (17,381 passed); eval unchanged from
  main 67dca15.
- Open: not caught: a made-up name or word in lower case, a name that opens a sentence and stands
  in the paragraph only as a common word ("Signal was used" beside "the cell signal"), an invented message without quote marks,
  two real names swapped, a real number moved to another fact. As on main, a claim whose quote ends in a full
  stop or comma that the document does not have there is dropped ("lena.ost." beside "lena.ost,");
  "Not covered" names its paragraph. Moving the mark out was tried here and taken back: it could
  store a quote cut before its "not" (Claude duet reviews). A later PR may do it with every such
  claim marked for the examiner. Also as on main, a quote cut short with no mark of its own ("I
  did" from "I did not take it") passes unmarked; #383 marks one that leaves out a "not", "only",
  "if" or the like. The re-test's other failures (dates
  left in an earlier paragraph, claim types, lost limits, vague claims) are separate changes. The
  extraction bars have not been re-measured on new documents.
- Affects: capabilities (Set up page, claim proposal, the sentence shown in the report's Timeline;
  report 0.48.0); no verdict path, no network use, no
  customer-facing claim
- Status doc: pending: in the Report version line, add "0.48.0 a Timeline sentence no longer ends
  at a short month before its day or at a rank (#379)"; in row 4 (Claims), add that Accept all
  also leaves out claims that write a name or number their paragraph does not; in the Claim
  proposal paragraph, replace what it says about names with "a claim
  with a name, number, date or time its paragraph does not write is marked and left out of Accept
  all; handles, accounts, files, labels and quotes that do not match still drop it", add "Set up
  lists each paragraph where a proposal was left out and each sentence with no proposed claim", and
  record that the 2026-12-24 extraction re-test failed 6 of 8 bars
