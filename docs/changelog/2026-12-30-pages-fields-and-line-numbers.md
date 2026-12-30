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
    say, a scan that text recognition could hardly read, numbers and words of a scan it was not
    sure of, black bars on a scan, a scan read from the text stored behind its picture, words under
    a bar or in the color of the paper, words struck through, and a comment that opens with a click.
    It stands in the import message, on step 1, in the audit log, after claim
    proposal and in the report's Limitations. The citation tracer reads the report's line and works
    it out again from the audit log.
  - Words the file holds in another order than the page shows them are read in the page's order:
    a form's blanks filled in late, tables and boxed forms cell by cell, two columns, chat bubbles,
    a word over a caret, the two halves of a court caption (parties first, then the title). The
    line numbers of transcripts are left out.
  - Scans: three passes of Tesseract are put together instead of one, drawn lines tell columns and
    cells, a crooked, turned or upside-down sheet is set straight, and a page with a gray stamp over
    its words is read a second time without it. New file `core/ingest/scan_page.py`.
- Where: PR #409 (draft)
- Verified: 2026-12-30, cloud container, $0, synthetic documents and the repository's own only.
  1,084 PDFs read by main 2342b3c6 and by an earlier commit of this branch (4a2247b2): 27 changed
  in their paragraphs, all of them documents of the kinds above and each compared by hand; 125
  only in a space between the parts of a word; none lost a letter. Since then 144 more changed:
  143 in the order of their court captions, 5 of these also in how a list is parted into its
  items, and one that now leaves out page numbers of three digits. 60 of them printed 8 other
  ways: turned, sideways, with a court's filing line, with words up the margin and with a slanted
  watermark all 60 read the same; with line numbers added 44 of 60 read the same and none loses a
  word. Five scans, plain, stamped and turned (Tesseract 5.3.4), read the same three ways. Five
  review rounds, each a fresh Opus 5.6 reader who saw no code and made documents of its own.
  Causes of words lost, changed or misplaced with nothing said on the page: 13, 8, 17 (150
  documents), 20 (302) and 13 (389 documents: 228 of 260 typed ones and 43 of 129 scans read fully
  right, 55 more scans with single misread letters only). All are fixed or named on the page but
  one, below. After the fixes the documents of rounds 4 and 5 were read again: a script counts
  about 3,000 words that differ from what was drawn, from about 12,500 before the fixes; what is
  left is mostly page headers, dot leaders and single misread letters.
  `tests/test_govdoc_pages.py` and `tests/test_page_order.py` hold the finds.
- Open: The fifth round still found faults, and no unseen documents were read after its fixes, so
  more are likely. A one-letter message in white on a dark chat bubble of a scan was lost with
  nothing said. A misread letter or digit that text recognition was sure of is not named (a street
  number read 4149 for 1149); every paragraph of a scan is marked as read by text recognition.
  Struck words of a scanned redline are read as the others are. Reading a scan takes longer than
  on main: on five scans, 1.7 to 6.7 seconds a page, where main took 1.2 to 3.3 (4-core cloud
  container, 2026-12-30; not measured on a Mac or on Windows). Line numbers are left out of a page
  only when its text, its count or its margins show that they number lines; else they stay in the
  text, as on a very short page or a page whose lines are no sentences. A field in a column of its
  own goes after the label right above it; with no label there it can join the line to its left. A
  page is read the way most of its sentences run; words that run another way are named and logged,
  in no paragraph, where main put them in one. A footnote repeated on several pages can still be
  taken for a page footer. Words inside a picture on a typed page are named, not read, so a chat
  shown as a screenshot in a typed affidavit is not. The local model's answer limit (1,024 tokens)
  can still cut off a long table's answer; step 3 then names the paragraph. No claim-reading run
  with a model was made on this reader, and no real government document was read. A case imported
  before keeps its old paragraphs until its document is imported again.
- Affects: capabilities (which documents can be read), customer-facing claims (none may say every
  page is read). Privacy: words from form fields are part of a paragraph and so of a prompt; no
  network change.
- Status doc: pending: in the version list and the component list, the affidavit reader becomes
  govdoc-pdf/7, the report 0.67.0 and the citation tracer 0.23.0. In section 8, "Other gaps",
  replace "a scanned affidavit is refused unless Tesseract is installed by hand" with "without
  Tesseract, which is installed by hand, a scanned page is named as not read and an affidavit of
  scans alone is refused", and add "words inside a picture, at an angle, in a stamp or a signature
  field, and which check boxes are checked, are named by page and not read; so are
  numbers a scan makes hard to read, black bars and comments that open with a click".
