## 2026-12-30: The government's document: turned pages, form fields, line numbers and what was not read (reader govdoc-pdf/7, report 0.67.0, tracer 0.23.0) (#409)
- Changed: The reader lost words without saying so, or stopped, on six kinds of document. Now:
  - A scan with a stamp or a court's filing line on it is read by text recognition like any scan.
    Without Tesseract the rest of the document is imported and the scan is named by its page.
    A document of scans alone still fails.
  - Words typed into a PDF's form fields, or laid over its page as text boxes, are read on the
    line where the page shows them. The audit log lists each as typed in, with its page.
  - The line numbers of pleading paper are left out of the text, counted and listed. Claim proposal
    no longer stops with an error on a document with no paragraph in its text.
  - A list item whose line ends after "p.m." or another abbreviation keeps its next line.
  - A page stored turned, or printed sideways, is read as its reader turns it. An italic letter's
    slant is no turn.
  - The parts of a word printed raised stay in the word ("5th", not "5 th").
  - A paragraph that gives 21 claims or more keeps them all (bound 200, was 20: one more and the
    whole answer was lost). An answer that still cannot be used is counted on step 3, by paragraph.
  - What is not read is named by its page: a scan without text recognition or on which it failed, a
    picture in which no words were found, a picture on a typed page, words at an angle, a stamp, a
    signature field, check boxes, a field the page does not show or whose kind the file does not
    say. It stands in the import message, on step 1, in the audit log, after claim
    proposal and in the report's Limitations. The citation tracer reads the report's line and works
    it out again from the audit log.
- Where: PR #409 (draft)
- Verified: 2026-12-30, cloud container, $0, synthetic documents and the repository's own only.
  1,084 PDFs read by main 2342b3c6 and by this branch: 27 change in their paragraphs, all of them
  documents of the kinds above and each compared by hand; 125 change only in a space between the
  parts of a word; no document loses a letter. 60 of them printed 8 other ways: turned, sideways,
  with a court's filing line, with words up the margin and with a slanted watermark all 60 read the
  same; with line numbers added 45 of 60 read the same and none loses a word. Five scans,
  plain, stamped and turned (Tesseract 5.3.4), read the same three ways. Two rounds of a
  fresh Opus 5.6 review found 13 and then 8 faults on new layouts; all 21 are fixed, and
  `tests/test_govdoc_pages.py` holds them with the finds.
- Open: Each review round still found faults, on ever odder layouts, so more are likely. Line
  numbers are left out of a page only when its text, its count or its margins show that they number
  lines; else they stay in the text, as on a very short page or a page whose lines are no sentences.
  A field in a column of its own goes after the label right above it; with no label there it can
  join the line to its left. A page is read the way most of its sentences run; words that run
  another way are named and logged, in no paragraph, where main put them in one. A footnote repeated
  on several pages can still be taken for a page footer. Words inside a picture on a typed page are
  named, not read. The local model's answer limit (1,024 tokens) can still cut off a long table's
  answer; step 3 then names the paragraph. No claim-reading run with a model was made on this
  reader, and no real government document was read. A case imported before keeps its old paragraphs
  until its document is imported again.
- Affects: capabilities (which documents can be read), customer-facing claims (none may say every
  page is read). Privacy: words from form fields are part of a paragraph and so of a prompt; no
  network change.
- Status doc: pending: in the version list and the component list, the affidavit reader becomes
  govdoc-pdf/7, the report 0.67.0 and the citation tracer 0.23.0. In section 8, "Other gaps",
  replace "a scanned affidavit is refused unless Tesseract is installed by hand" with "without
  Tesseract, which is installed by hand, a scanned page is named as not read and an affidavit of
  scans alone is refused", and add "words inside a picture, at an angle, in a stamp or a signature
  field, and which check boxes are checked, are named by page and not read".
