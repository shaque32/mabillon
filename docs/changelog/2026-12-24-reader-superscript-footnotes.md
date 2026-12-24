## 2026-12-24: The affidavit reader reads footnote marks written as ², and half a sentence never reaches the model (govdoc-pdf/6) (#PR)
- Changed: in the claim extraction re-test a sentence that ran past a footnote was cut in two
  ("Notably, none of" / "the 212 messages was sent ..."), and the model proposed the opposite of the
  document. The footnote opened with the character ², which the reader did not know as a mark. (1)
  Marks (`core/ingest/govdoc.py`): the ten superscript digits are one class, with or without a space
  before the note's text, and "2" and "²" are the same mark whichever of the two the text or the
  note uses. A mark is left out of its sentence, and listed as left out, only when a footnote on its
  page opens with it. A superscript after a digit, a unit or a single letter (10³, m², x²) always
  stays. A raised plain digit there stays when the page has another place for that mark. (2)
  Footnote blocks are also found in type of the body's size after a gap, right under a full page,
  under a rule of underscores (now listed with the left-out lines), as "2." or "(2)", and when a
  note runs on to the next page. A small table numbered 1, 2, 3 is no longer taken for one. (3) A
  header, footer or Bates stamp set outside the margin band, on every other page, or naming its own
  page no longer lands in a sentence. Such a line must stand apart from the text, at one height,
  with the same words, and its numbers must be the same or count the pages. (4) A sentence is read
  across a page break after "Mr.", after "a.m.", ";" or ":" when it goes on in lower case, after ":"
  before a quote, and in a numbered paragraph after a closing bracket or quote mark with no full
  stop. It is also read over a double-spaced line gap, and through a full line in capitals. (5) Two
  faults of the PDF text layer: a real number next to a raised mark could be dropped ("lasted 3
  minutes" read as "lasted minutes"), and a mark could be read as a number in the sentence ("called
  from 4 an iPhone"). (6) What the reader still cannot join says so on the claim page and in the
  report (report 0.45.3): a paragraph that opens mid-sentence, and an unnumbered paragraph at the
  top of a page that may be the rest of the numbered one before it. (7) `core/claims/propose.py`
  keeps a sentence found cut (`govdoc.cut_ends`) from the model and sends the rest of its paragraph.
  The end of the proposal, the CLI and the audit-log entry (`cut_sentences`) say how many and where.
- Where: local only
- Verified: 75 new reader tests, counting each parameter, and 2 for the proposal. Against the reader
  on main (eca1268) 62 tests in the reader's test file fail. Every stored paragraph of 21 public and
  synthetic documents (2,665 rows), old reader against new: 18 documents identical. The re-test's d3
  gets its cut sentence back and loses three marks; d6 gets back two sentences cut at a
  double-spaced line; the v5 public-image affidavit gets back paragraph 37, cut inside a telephone
  number ("(919)" / "205-9852"). On 1,500 drawn affidavits over a random grid of layouts (17,303
  paragraphs) the old reader got 8,589 paragraphs wrong and the new one 42: 40 at a page break
  between two sentences, where the second part carries the note, and 2 cut after "Det.", where both
  parts do. The grid was written while fixing the reader, so it shows the kinds of fault covered,
  not how often real documents have them. Of 44 single layouts with a known answer the old reader
  got 33 wrong and the new one 5. No sentence of the 18 affidavits and reports among the 21
  documents is held back; 26 are in the three image-creation logs, all tables or lines cut
  mid-sentence. Cloud container, 2026-12-24. The full suite and make eval were not run on this
  branch (unverified), and no model was run.
- Open: a page break between two sentences of one numbered paragraph is noted, not joined: nothing
  printed tells it from a new paragraph. A header printed on one page only, with no page number,
  still lands between two halves of a sentence, and so can a short line in capitals inside a
  sentence; both halves are then noted and kept from the model. When the document skips a printed
  number and leaves no space between paragraphs, the later paragraphs are read as one, with no note.
  A half sentence that starts with a capital after a full stop is not seen. OCR pages give no type
  sizes, so only a note that opens with a superscript character after a gap is split off there. A
  mark whose footnote stands on another page stays in the text. A document imported with
  govdoc-pdf/5 keeps its stored paragraphs, and importing it again is refused if they differ.
- Affects: capabilities (claims proposed from an affidavit, what the claim page and the report say
  beside a paragraph)
- Status doc: pending: (1) in the header's version line, change "affidavit reader govdoc-pdf/5 since
  #365, re-read at `d382116`" to "affidavit reader govdoc-pdf/6 since #PR", and after "0.45.2 since
  #370, re-read at `906655e`" add "; 0.45.3 since #PR". (2) In "Report version", change "0.45.2 on
  main" to "0.45.3 on main" and add "0.45.3 a paragraph that opens mid-sentence, or may be the rest
  of the one on the page before, says so (#PR)". (3) In the component versions, change
  "`govdoc-pdf/5` (`core/ingest/govdoc.py`, #300, #365)" to "`govdoc-pdf/6`
  (`core/ingest/govdoc.py`, #300, #365, #PR)". (4) In the limits, after "The affidavit reader keeps
  a paragraph whole across page breaks, footnote marks, footnote blocks and pleading line numbers
  (govdoc-pdf/5, #300;" change govdoc-pdf/5 to govdoc-pdf/6 and add "#PR reads marks written as
  superscript characters, and keeps a sentence it finds cut from the claim model, with a note on the
  claim page; a page break between two sentences of one paragraph is noted, not joined, and a
  skipped paragraph number with no space between paragraphs joins those after it;". (5) In the list
  of merged changes, add "affidavit reader govdoc-pdf/6, footnote marks written as superscript
  characters and cut sentences (#PR)".
