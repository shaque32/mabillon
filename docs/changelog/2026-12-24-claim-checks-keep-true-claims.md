## 2026-12-24: Claim checks keep true claims, and Set up names what a proposal left out (#379)
- Changed: the claim-extraction re-test of 2026-12-24 failed, and 19 of the 20 gold claims missing
  in its first pass were true claims our own checks had dropped ("According" and "Among" read as
  names, "iMessage" against "iMessages", a full stop inside a closing quote mark where the
  affidavit has a comma). Now:
  - A full stop or comma just inside a closing quote mark that is not the document's is moved
    outside it, so the stored quote is the document's words. Code pairs the paragraph's quotation
    marks and does this only where the claim quotes the whole of one quotation: "I did." cut from
    "I did not take it", or "she said 'I took it." from "she said 'I took it' but that was a lie",
    still drops the claim, as any other mismatch does (Claude duet reviews). So does a paragraph
    whose marks do not pair up, or a single-quoted message with no comma or stop before its end.
  - A capitalised word, number, date or time the paragraph does not write no longer drops a claim.
    Set up marks the claim with it ("Signal" is not in this paragraph as written), and Accept all
    leaves the claim to the examiner. Handles, accounts, files, labels ("Phone C") and digits found
    nowhere in the paragraph still drop it, and accounts, files, labels, dates and times are now
    read whole ("@lena" is not written by "@lena.ost", nor "9:05 a.m." by "9:05 p.m.").
  - "Not covered", under the claims on Set up, names each paragraph where a proposal was left out
    and why, each paragraph the model did not read, and each sentence, or part of one, that no
    proposed claim came from. Before, the app gave one total and pointed to the audit log.
  - Sentence splitting no longer ends a sentence at "Feb. 20" or "Det. Smith". The report's
    Timeline prints that sentence, so it is report 0.50.0 (#369, #380 and #336 take the numbers
    before it): a bundle made by an older build is told apart by its version.
- Where: PR #379
- Verified: replay of stored model answers, no new model calls. In the re-test's two passes the old
  checks dropped 37 of 816 proposals; all 37 come through, and none of the 1,842 stored proposals
  (these two passes, the 2026-12-15 runs, x4a, x4b) is dropped; 4 are marked. 415,248 planted fakes
  in 1,362 shapes (names, handles, files, labels, numbers, dates, quotes): 0 come through
  unmarked. The rules were written against these same documents and shapes, so this shows no
  regression, not a pass rate on new documents. Full tests (17,379 passed); eval unchanged from
  main 67dca15.
- Open: not caught: a made-up name or word in lower case, a name that opens a sentence and stands
  in the paragraph only as a common word ("Signal was used" beside "the cell signal"), an invented message without quote marks,
  two real names swapped, a real number moved to another fact. As on main, a quote cut short with
  no full stop inside it ("I did" from "I did not take it", "she said 'I took it") is still the
  document's words and passes unmarked; #383 marks one that leaves out a "not", "only", "if" or the
  like. The re-test's other failures (dates
  left in an earlier paragraph, claim types, lost limits, vague claims) are separate changes. The
  extraction bars have not been re-measured on new documents.
- Affects: capabilities (Set up page, claim proposal, the sentence shown in the report's Timeline;
  report 0.50.0); no verdict path, no network use, no
  customer-facing claim
- Status doc: pending: in the Report version line, add "0.50.0 a Timeline sentence no longer ends
  at a short month before its day or at a rank (#379)"; in row 4 (Claims), add that Accept all
  also leaves out claims that write a name or number their paragraph does not; in the Claim
  proposal paragraph, replace what it says about names with "a claim
  with a name, number, date or time its paragraph does not write is marked and left out of Accept
  all; handles, accounts, files, labels and quotes that do not match still drop it", add "Set up
  lists each paragraph where a proposal was left out and each sentence with no proposed claim", and
  record that the 2026-12-24 extraction re-test failed 6 of 8 bars
