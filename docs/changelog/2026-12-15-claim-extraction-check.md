## 2026-12-15: Claim extraction check: Opus finds the claims but splits them unsafely (#298)
- Changed: new eval-only check of claim proposal with bars fixed before the run
  (`eval/probe/claim_extraction.py`: split-aware coverage with anchors, grounding, code flags,
  a grading sheet that hides gold) and an affidavit read check
  (`eval/probe/govdoc_read_check.py`: the ingester against the author's text or pdfplumber).
  No product code changes. Part of the pre-pilot validation push.
- Where: PR #298
- Verified: claude-opus-5-5 medium, signed prompt claims.md v1.0, main 5d9e6bf, 2026-12-15,
  cloud container, about $4.00. Five synthetic affidavits (case01, 03-06; bars judged on
  case03-06, 161 gold claims), two passes, plus two fresh affidavits written by a session with no
  repo access (pleading paper; footnotes and running header). 758 unique proposals graded by
  fresh graders that saw only paragraph and proposal; gold coverage graded separately. Results:
  coverage by the code matcher 96.3% both passes (case03 88% on pass 1, below the 90% per-case
  bar); graded coverage 0 gold claims missing, 148 and 151 of 161 fully covered; grounding 0
  made-up quotes, numbers, handles or names in 1,026 proposals; 12-17 proposals drop a scope or
  qualifier (bar 0); 51-54 typed communication, timing or count but stating a meaning, identity
  or event-relative time (bar 0); 24-27% name no record ("the text was sent on March 7", bar 2%);
  precision 88.2% and 90.2% with 8 and 3 not stated (bar 90%, 0). Fresh documents: code matcher
  69% and 44%, graded 39/42 and 39/45 covered, mostly from the PDF reader. Read check: our five
  PDFs match pdfplumber; pleading line numbers are read into paragraph text, a footnote marker
  splits a paragraph from its number, a footnote block stops a page-break paragraph from joining
  (one negation cut off; Opus then proposed the opposite meaning), and a scanned PDF is refused
  with Tesseract wording, which no installer ships. New tests: tests/test_claim_extraction_check.py.
  Results and per-item grades: project files baker/validation/claim-extraction/2026-12-15/.
  Scorer 1.0.2 after a Claude review (names case-insensitive, "n't" flag, missing bar cases
  fail, no-gold documents and unpriced models refused, cut-off cases set aside, read-check
  reference paragraphing): rescoring both passes and the fresh documents gives identical numbers.
  Scorer 1.0.3 after the Grok review: the spend cap now stops a case (1.0.2's cap error was
  dropped as one bad output, so a capped case read as "nothing proposed"), and any case with a
  failed model call is set aside; a missing bar case fails B1-B6, not only B1; score reads only
  the databases run.json lists, each checked by sha256, with the model recorded; a grade matches
  only the claim type it was graded for; a `--doc` PDF must be pinned by sha256 in `FRESH_DOCS`
  (x4a, x4b) before any model is built; the read check fails an unlabeled paragraph that holds
  words outside the reference's unnumbered text, and says contamination is "not checked" without
  a reference. Rescoring pass 1, pass 2 and the fresh documents under 1.0.3 (each with a run.json
  written for it and the claim type added to each grade from its grading sheet) gives identical
  bar results. The new contamination check fails x4a and x4b on main (as the read check already
  did) and passes both with the reader fix (#300).
  Scorer 1.0.4 after Grok round 2: a case with any model call stored as an error (an empty
  answer included, which 1.0.3 still scored as "nothing proposed") is cut off, matched on the
  stored outcome rather than the wording, and never recorded in run.json; `--cases` takes only
  the eval's cases; a fresh PDF is hashed once and those same bytes are ingested.
- Open: bars B1 and B3-B6 fail; fixes not started (signed prompt v1.1 needs Arsh's approval; code
  guard; ingest fixes; scan wording or bundled OCR). Graders are Claude sessions; a 20-row human
  spot-check is pending. Synthetic documents only; real affidavits are messier. One code-matcher
  miss (case03 C10) is a scorer artifact (Russian words not counted). case03-06 are spent for B3-B6
  once the prompt changes; a third fresh document (scanned) is held in reserve, unopened. Stored run
  folders from before 1.0.3 have no run.json listing their databases and grades without a claim
  type, so 1.0.3 refuses to score them as they are; their 1.0.2 results stand. The sealed
  re-measure set's PDFs must be added to `FRESH_DOCS` (by hash only) before its run.
- Affects: customer-facing claims (claim proposal output needs examiner editing before audit;
  scanned affidavits need a manual Tesseract install); no capability, privacy or runtime change.
- Status doc: pending: section 7, add under the claim proposal results: "Claim extraction check,
  2026-12-15 (claude-opus-5-5 medium, claims.md v1.0, main 5d9e6bf, synthetic, two passes,
  fresh graders): coverage 96.3% by the code matcher, 0 gold claims missing by graders; 0 made-up
  quotes, numbers or names; but 24-27% of proposals name no record, 13-14% have a type that lets
  code checks alone support a meaning, identity or event-relative claim, precision 88-90%. Bars
  B1 and B3-B6 fail (baker/validation/claim-extraction/2026-12-15/RESULTS.md)." Section 9, add:
  "The affidavit reader mis-reads pleading paper (margin line numbers go into paragraph text) and
  footnotes (a marker line or footnote block splits a paragraph from its number or from its
  next-page continuation); a scanned affidavit is refused unless Tesseract is installed by hand,
  and no installer ships it."
