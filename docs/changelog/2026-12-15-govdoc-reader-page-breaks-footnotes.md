## 2026-12-15: Affidavit reader keeps paragraphs whole across page breaks, footnotes and pleading paper
- Changed: the affidavit reader (`core/ingest/govdoc.py`, parser govdoc-pdf/4) no longer cuts
  paragraphs in four layouts found by the claim extraction and fidelity checks: a short all-capitals
  last line that ends the sentence ('... the name "ThisIs' / 'DFIR."') stays in its paragraph
  instead of becoming a "heading"; a raised footnote mark is left out of the text (and listed with
  the left-out lines), so the sentence around it stays one paragraph; a footnote block at the foot
  of a page (below a gap, smaller font, opening with its mark) becomes its own paragraph, numbered
  after the body, and no longer stops the paragraph above it from joining its next-page
  continuation; a pleading-paper line-number column (bare numbers 1, 2, 3 ... at the left edge, at
  least 10) is page furniture, and its line pitch sets the page's paragraph gap. A page-break
  continuation that opens in lower case now joins even when the page ended on a closing quote.
  Readers of paragraph text now read a paragraph whole across a page break, where they read one
  page's part before: claim proposal (`load_paragraphs`, so the model sees the whole paragraph;
  a paragraph's claims on any part count as its claims), the claim page's "Paragraph as printed"
  (`core/review/status.py`) and the Timeline's stated times and sentences (`core/timeline/stated.py`,
  `check.py`). Stored rows are unchanged: one row per page part, same para_no. A scanned
  affidavit on a computer without Tesseract is now refused in plain words ("page 1 of this PDF is
  a scan, with no text to read ... Ask for a text PDF of the document, or install Tesseract ..."),
  with the technical detail after. The reader never joins across a numbered paragraph: once
  numbering has started, the next printed number always starts a paragraph, even after a line
  that stops mid-sentence. Where a reading is a layout guess, the claim page and the report say so
  next to the paragraph's place (`govdoc.page_break_note`): "read as running on from page 3 to
  page 4; check on the printed pages that it does" for any page-break join other than a sentence
  running on in lower case, and "ends mid-sentence on page N and may be incomplete" for a
  paragraph that stops mid-sentence with more document after it.
- Where: branch local/reader-fix (PR to follow, after #298)
- Verified: new tests/test_govdoc_layouts.py (17 tests, including a planted false join across a
  numbered paragraph and a join by layout guess that must be flagged; drawn PDFs: each failed before the fix,
  except the two guard tests); tests/test_govdoc.py and related suites pass. Dev affidavits,
  reader rows before and after (cloud container, 2026-12-15): Android 13 (v4) para 3 gets back
  'DFIR."', para 129 'SUBJECT-1.', and a page-9 continuation joins its para 148; v5 held-out
  affidavit (already run) paras 55 and 124 get back their last line; iOS 15 106-claim affidavit
  unchanged (para 59 was already one para_no; its readers now see it whole). Read check on the two
  fresh claim-extraction documents: pleading paper 4 differing paragraphs to 1, footnotes 5 to 4,
  the 4 left being reference artifacts (the reference text keeps "[1]" marks; the last numbered
  paragraph swallows the signature block). make eval: see the PR.
- Audit path (v6 driver, eval/validation/hickman_run.py, claims given): verdicts do not read
  the changed code (the filler reads the claim's own stored row, core/audit/assumption_filler.py
  paragraph_text, unchanged; stance and checks read records). The reader does run there (the
  rendered affidavit is imported), and the report's claim headings and Timeline read the changed
  code, so shown output can change on an affidavit with page breaks. On the three dev affidavits
  one paragraph each gets the "running on" note (A13 148, iOS 15 40, v5 137).
- Open: footnote detection needs the PDF's font sizes, so OCR pages never split a footnote off.
  Line numbers printed on the same baseline as body text (some pleading templates) are not
  handled. A file imported before this change re-imports with AlreadyImportedError (parse
  differs), by design. The paragraph list on the setup screen (ui/pages.py) still lists one row
  per page part. hickman_run attaches a page-crossing claim to its last page part (labels map to
  the later row), so the filler sees only that part; that is the accuracy thread's file. Expect a
  small conflict with PR #299 in core/timeline/stated.py.
- Affects: customer-facing wording of the scan refusal; claim proposal input and two screens (claim page, Timeline) on affidavits with page
  breaks, footnotes or pleading line numbers; no verdict rule, model job, privacy or network change.
- Status doc: pending: section 9, replace the affidavit reader limits line from the claim
  extraction check (#298) with: "The affidavit reader keeps a paragraph whole across page breaks,
  footnote marks, footnote blocks and pleading line numbers (govdoc-pdf/4); on OCR pages it cannot
  tell footnotes from body text."
