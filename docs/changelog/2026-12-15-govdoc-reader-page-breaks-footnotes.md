## 2026-12-15: Affidavit reader keeps paragraphs whole across page breaks, footnotes and pleading paper (#300)
- Changed: the affidavit reader (`core/ingest/govdoc.py`, parser govdoc-pdf/4) no longer cuts
  paragraphs in four layouts found by the claim extraction and fidelity checks: a short all-capitals
  last line that ends the sentence ('... the name "ThisIs' / 'DFIR."') stays in its paragraph
  instead of becoming a "heading"; a raised footnote mark is left out of the text (and listed with
  the left-out lines) when a footnote block on the same page opens with that mark, so the
  sentence around it stays one paragraph, and any other raised number or symbol stays in the
  text, joined with a space ('$25 00', '10 3'), since it may be part of a value; a footnote block at the foot
  of a page (below a gap, smaller font, opening with its mark) becomes its own paragraph, numbered
  after the body, and no longer stops the paragraph above it from joining its next-page
  continuation; a bare number after text counts as a mark only when set smaller than that text
  (or, with no font sizes, well clear of its descenders), so 'see page 4' keeps its 4; a pleading-paper line-number column (bare numbers 1, 2, 3 ... at the left edge, at
  least 10) is page furniture, and its line pitch sets the page's paragraph gap. A page-break
  continuation that opens in lower case now joins when the page ended on a closing quote or
  bracket ('asked "This Is DFIR," / and then'), never after a full stop or colon and never when
  the page opens with a lettered or roman item ('a. On March 3').
  Readers of paragraph text now read a paragraph whole across a page break, where they read one
  page's part before: claim proposal (`load_paragraphs`, so the model sees the whole paragraph;
  a paragraph's claims on any part count as its claims), the claim page's "Paragraph as printed"
  (`core/review/status.py`) and the Timeline's stated times and sentences (`core/timeline/stated.py`,
  `check.py`; each stated time names the page it is printed on). Stored rows are unchanged: one row per page part, same para_no. A scanned
  affidavit on a computer without Tesseract is now refused in plain words ("page 1 of this PDF is
  a scan, with no text to read ... Ask for a text PDF of the document, or install Tesseract ..."),
  with the technical detail after. The reader does not join across a numbered paragraph: once
  numbering has started, the next printed number starts a paragraph after a finished sentence,
  at the top of a page, or after a line that stopped short of the margin with room for the
  number, even mid-sentence; after a full line it is a wrapped sentence ('... they met on
  January / 5. They then ...'). Where a reading is a layout guess, the claim page and the report say so
  next to the paragraph's place (`govdoc.page_break_note`): "read as running on from page 3 to
  page 4; check on the printed pages that it does" for any page-break join other than a sentence
  running on in lower case, and "ends mid-sentence on page N and may be incomplete" for a
  paragraph that stops mid-sentence with more of the body after it (footnotes do not count).
  After the Grok review (round 1): the case import's summary counts the header and footer lines
  and footnote marks left out, and its audit-log entry (`case.import`, `left_out`) lists them,
  page by page; a claim's place names every page its paragraph is printed on ("pages 3 to 4,
  paragraph 5"); the filler, the testability step and verify-bundle replay read a claim's whole
  paragraph (`assumption_filler.paragraph_text` now returns `govdoc.whole_text`, filler 19), so a
  claim stored on a paragraph's first page part is never dated by another part's year; report
  0.44.0.
- Where: PR #300
- Verified: new tests/test_govdoc_layouts.py (22 tests; 5 added for the Claude review's
  findings, each failing before its fix; including a planted false join across a
  numbered paragraph and a join by layout guess that must be flagged; drawn PDFs: each failed before the fix,
  except the two guard tests); tests/test_govdoc.py and related suites pass. Dev affidavits,
  reader rows before and after (cloud container, 2026-12-15): Android 13 (v4) para 3 gets back
  'DFIR."', para 129 'SUBJECT-1.', and a page-9 continuation joins its para 148; v5 held-out
  affidavit (already run) paras 55 and 124 get back their last line; iOS 15 106-claim affidavit
  unchanged (para 59 was already one para_no; its readers now see it whole). Read check on the two
  fresh claim-extraction documents: pleading paper 4 differing paragraphs to 1, footnotes 5 to 4,
  the 4 left being reference artifacts (the reference text keeps "[1]" marks; the last numbered
  paragraph swallows the signature block). After the Claude review fixes: reader rows identical
  on all nine dev and check affidavits (A13, v5, case01, case03-06, x4a, x4b); read check passes
  all seven; related suites (govdoc, claim, timeline, stated, job, status, casework, bundle,
  changelog) 861 passed; make eval metrics identical to main.
- Audit path (v6 driver, eval/validation/hickman_run.py, claims given): the filler now reads a
  claim's whole paragraph (filler 19), so an assumption on a page-crossing paragraph can be
  filled differently: it may read a value printed past the break, or refuse a day that two
  printed years make ambiguous. Paragraphs that stay on one page read exactly as before. The
  reader also runs there (the rendered affidavit is imported), and the report's claim headings
  and Timeline read the changed code, so shown output can change on an affidavit with page
  breaks. On the three dev affidavits
  one paragraph each gets the "running on" note (A13 148, iOS 15 40, v5 137).
- Open: footnote detection needs the PDF's font sizes, so OCR pages never split a footnote off.
  Line numbers printed on the same baseline as body text (some pleading templates) are not
  handled. A file imported before this change re-imports with AlreadyImportedError (parse
  differs), by design. The paragraph list on the setup screen (ui/pages.py) still lists one row
  per page part. The filler change (filler 19) sits in this PR because the reader change needs
  it: alone, the reader stored a page-crossing claim on its first part while the filler read
  only that part, which could date a claim by another part's year (Grok round 1). The accuracy
  thread, which owns assumption_filler.py until the v6 tag, was told; under its rule the
  later-merging filler PR renumbers. v5 replay of the affected claims (V037, V054, V055, V061,
  V110, V131) is not run here: the replay tool sits in the accuracy thread's container
  (unverified). A raised mark whose footnote sits on another page stays in the text (no
  cross-page note matching). The report version is 0.44.0, taking the number after #299's
  0.43.0; whichever merges second keeps its number above the other's. Expect a small conflict
  with PR #299 in core/timeline/stated.py.
- Affects: customer-facing wording of the scan refusal; claim proposal input, the assumption
  filler's paragraph (filler 19) and two screens (claim page, Timeline) plus the report (0.44.0)
  on affidavits with page breaks, footnotes or pleading line numbers; the import summary; no
  verdict rule, privacy or network change.
- Status doc: pending: section 9, replace the affidavit reader limits line from the claim
  extraction check (#298) with: "The affidavit reader keeps a paragraph whole across page breaks,
  footnote marks, footnote blocks and pleading line numbers (govdoc-pdf/4); on OCR pages it cannot
  tell footnotes from body text."
