## 2026-12-15: Citation tracer, and cited text kept whole on the screens and in the report (#299)
- Changed: Validation of citations and report fidelity (plan baker/plans/validate-fidelity.md).
  New eval/fidelity/trace_citations.py, an independent tracer that imports nothing from core/
  or ui/: it reads the rendered pages and the original inputs (LEAPP output zips, UFDR
  report.xml, the affidavit by pdftotext) and checks that every cited span is the source's or
  the document's own text, that every message bubble, record line, record table row and
  UTC/local/raw time shown is its record's original row, and that each cited record's stored
  fields are its row's values. eval/fidelity/plant_faults.py plants display faults (a changed
  character, a time a minute off, a flipped direction, a changed number, raw value or app name)
  and counts how many the tracer catches. Display fixes it found, each with a test: a Timeline
  sentence no longer ends at a full stop inside the message it quotes (core/timeline/stated.py);
  a number keeps its "(" area code bracket ("(919) 928-2177", core/timeline/check.py); an
  account's cited name no longer takes in the colon after its id, the handle written after it
  ("acct:x/This Is DFIR Two" showed "Instagram 49849116416/This"), or stops at a space inside
  its id ("GroupMe name:participants:name:DFIR"), core/report/names.py; and the report no longer
  raises KeyError on an item counsel reviewed (core/report/html.review_label; no screen creates
  counsel reviews yet), and its verdict trace no longer shows a counsel acceptance as the AI
  reviewer's dismissal. Report 0.43.0.
- Where: PR #299
- Verified: tests/test_fidelity_tracer.py, tests/test_report_review_label.py and new cases in
  tests/test_report_names.py, test_timeline_stated.py, test_timeline_case01.py. Free replays on
  main 5d9e6bf plus this branch (no model calls, $0; cloud container, 2026-12-15): v5 two-phone
  LEAPP (157 pages, 44,421 cited spans), Hickman Android 13 UFDR (157 pages, 44,563) and iOS 15
  UFDR (113 pages, 34,202): 0 wrong times, 0 wrong values, 0 records without their original
  row. Planted faults: 175 of 175 caught on v5 and on Android 13. An independent session re-ran
  the tracer at c75bcb7 (fidelity/runs/rerun-2026-12-15) and found two gaps, both fixed here:
  account ids joined by "/" printed raw (a review fix had dropped "/" as an id end), and the
  tracer skipped a cited span right after a label's closing tag (about 1% of spans). Before the display fixes the v5 pages had 336 cut
  spans (90 numbers without "(", 246 sentences cut at a quoted full stop). make eval
  identical to main 5d9e6bf (CI on f924dab: case01 model-free accuracy 1.00, 0 false
  supported; unreviewed 0.70, report only; case02 aggregate 0.90, 0 false supported).
- Open: lowercased claim quotes in the time check's "searched" line (54 on v5) are fixed on
  #287 (time 1.2.1), not here. LEAPP MMS bodies trimmed at their ends (73 shown on v5) belong to
  the ingestion validation. The document reader splits a paragraph at a page break and at a
  short last line (A13 paragraph 3, iOS 15 paragraph 59), so "Paragraph as printed" and the
  Timeline's sentence show part of it; the claim-extraction validation fixes the reader.
  Directions the source states nowhere (the importer gave them; 56 bubbles on v5) are listed,
  not judged. Many cited spans hold Mabillon's words beside source text (app names, "unknown",
  call lines); the tracer accepts them only when each source piece traces exactly, and a markup
  change that cites only the source's words is left to a later PR.
- Affects: customer-facing claims (what the screens and report cite is the source's text, and
  the report's version moves to 0.43.0); capabilities (a fidelity tracer under eval/); privacy
  and performance: none.
- Status doc: pending: in the report section, report version 0.43.0 (cited names and Timeline
  sentences kept whole; counsel reviews shown as counsel's); in the validation section, add
  "Citation tracer (eval/fidelity, 2026-12-15): v5 LEAPP, A13 and iOS 15 UFDR free replays, 0
  wrong times or values; 175/175 planted display faults caught".
