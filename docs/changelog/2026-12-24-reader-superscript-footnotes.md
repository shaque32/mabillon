## 2026-12-24: The affidavit reader reads footnote marks written as ², and half a sentence never reaches the model (govdoc-pdf/6) (#384)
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
  report (report 0.54.0): a paragraph that opens mid-sentence, an unnumbered paragraph at the top
  of a page that may be the rest of the numbered one before it, and a raised number in a sentence
  (15). (7) `core/claims/propose.py` keeps a sentence found cut (`govdoc.cut_ends`) from the model
  and sends the rest of its paragraph. The end of the proposal, the CLI and the audit-log entry
  (`cut_sentences`) say how many and where, and the "Not covered" list on Set up shows each of them
  with the reason (`core/claims/left_out.py`).
  An independent agent then attacked the reader with a generator of its own, and fixed what it
  found: (8) printed numbers are followed in the column where they stand, with up to five skipped or
  one repeated, from any first number, and as "¶ 7"; before, the paragraphs after a skipped number
  were read as one. (9) Headings in bold, and paragraphs with no space, indent or number between
  them, are told apart by the short last line. (10) In a document whose paragraphs open with an
  indent, a page break between two sentences of one paragraph is joined. (11) Footnotes set at 0.9 of
  the text's size, under a drawn line, or right above a page number are found, and a numbered
  paragraph is not taken for one. (12) A letter that the PDF text layer reports twice is read once,
  a word printed in pieces is one word, a hyphen at a line's end is a hyphen and no control
  character, and a header that the file prints among the lines of the text stays out of the
  paragraph. (13) The last words of a sentence that two pages both open with are not a header.
  (14) A claim that joins a word the page parts at a line's end ("counter-" / "feit") was thrown
  away as not in the paragraph. `core/claims/extract.py` now reads such a word either way in a
  claim's quotes and in the words it says it came from; digits are never run together.
  The overseer's check then found one more fault: (15) a small raised mark whose footnote is printed
  on the page before or after stayed in the sentence as a number ("919 calls, of which 12  126 were
  to"). It is now left out, and listed as left out, when a footnote on the neighbouring page opens
  with it, that footnote has no mark on its own page, and the mark is the next number due where the
  document's marks run 1, 2, 3 in reading order. A raised number that stays in the text (a power
  such as 10 and a raised 3 aside) is listed in the import's `import.rows` audit-log entry, and the
  claim page and the report say that a raised number stands in a sentence and may be a footnote's
  mark. A footnote whose raised number counts on from the one above it is a footnote of its own even
  if its mark is on another page.
- Where: PR #NNN, in place of #384
- Verified: 75 reader tests by the reader's author and 2 for the proposal; 27 more by the agent that
  attacked it (`tests/test_govdoc_attack.py`), 25 of which fail on the author's version, and 5 for
  the "Not covered" list. The comparison below is by that agent, not by the author. It then fixed
  the reader, so the fixes are its own, and the documents counted were drawn after the last fix. On
  1,600 drawn affidavits in varied styles (41,231 paragraphs, items, headings and table rows), read
  by the reader on main (eca1268), the author's version, and this one: read wrong 9,998 / 7,595 /
  1,349; numbered paragraphs wrong 4,684 / 3,060 / 293 of 18,128; part sentences a model would get
  16,795 / 3,049 / 301, with no note 6,194 / 1,740 / 146 (87 of these are headers or drawn rules).
  Every printed character is in a paragraph or in the left-out list, once, in all 1,600. 210 blocks
  in 66 documents that the reader on main reads right are read wrong here, 138 of them table rows
  read into the text beside them. The styles were invented, so this does not say how often real
  documents fail. Of 21 stored public and synthetic documents 15 read as on main. The re-test's d3
  gets its cut sentence back; d6 gets back two sentences and its caption is cut at a blank line; the
  v5 public-image affidavit gets back paragraph 37; the three image-creation logs lose 1,772 letters
  that were read twice. No sentence of the 18 affidavits and reports among them is held back. Cloud
  container, 2026-12-24. The parted-word fix changes none of the 1,842 stored proposals. Full tests:
  17,811 passed; `make eval` identical to main at 67dca15; both with (15) in. No model was run. For (15): 6 tests. On the
  overseer's 80 documents set by LibreOffice Writer and Typst (7,053 body sentences; Typst with
  scaled marks, as Word sets them), before and after (15): sentences cut or with foreign words 12 /
  9, of these with no note 3 / 0, footnotes not whole 1 / 1. On 400 documents from the same
  generator, those 80 among them (35,666 sentences): 38 / 27, with no note 8 / 2, no sentence whole
  before and cut after; 17 marks were left out this way. The 21 stored documents read the same. The
  1,600 drawn ones read the same, but for one footnote split off the one above it (footnotes wrong
  279 / 277), and 51 paragraphs in 19 of them now carry the raised-number note.
- Open: a paragraph with no number, indent or space before it, whose line before is nearly full, is
  read into the one above, with no note. A table with no space around it is read into the text
  beside it. In a document without indents a page break between two sentences of one paragraph is
  not joined; it is noted only after a numbered paragraph, and between two paragraphs without
  numbers nothing says so. A footnote that runs on to the next page with no drawn line and no smaller type
  can end up inside a sentence. 80 whole sentences in the 1,600 drawn documents were held back as
  half ones; they show in the "Not covered" list. A half sentence that starts with a capital after a
  full stop is seen only at a page break after an abbreviation, and only in a numbered paragraph.
  OCR pages give no type sizes, so only a note that opens with a superscript character after a gap
  is split off there. A raised mark whose footnote is on the page before or after stays, with a
  note, when it does not fit the count of the marks; a mark written as a superscript character (²)
  with its footnote on another page stays in the text as printed, with no note. A mark set in the
  font's own superscript shapes, at the text's size, stays in the sentence, with no note (25 in a
  Typst set of 80 documents, 27 on main); Word does not set marks that way. A document imported with
  govdoc-pdf/5 keeps its stored paragraphs, and importing it again is refused if they differ.
- Affects: capabilities (claims proposed from an affidavit, what the claim page and the report say
  beside a paragraph, the "Not covered" list)
- Status doc: pending: (1) in the header's version line, change "affidavit reader govdoc-pdf/5 since
  #365, re-read at `d382116`" to "affidavit reader govdoc-pdf/6 since #384", and after "0.45.2 since
  #370, re-read at `906655e`" add "; 0.54.0 since #384". (2) In "Report version", change the number on
  main to "0.54.0 on main" and add "0.54.0 a paragraph that opens mid-sentence, may be the rest of
  the one on the page before, or holds a raised number that may be a footnote's mark, says so
  (#384)". (3) In the component versions, change
  "`govdoc-pdf/5` (`core/ingest/govdoc.py`, #300, #365)" to "`govdoc-pdf/6`
  (`core/ingest/govdoc.py`, #300, #365, #384)". (4) In the limits, after "The affidavit reader keeps
  a paragraph whole across page breaks, footnote marks, footnote blocks and pleading line numbers
  (govdoc-pdf/5, #300;" change govdoc-pdf/5 to govdoc-pdf/6 and add "#384 reads marks written as
  superscript characters, and keeps a sentence it finds cut from the claim model, with a note on the
  claim page and the sentence in the 'Not covered' list; a page break between two sentences of one
  paragraph is joined only where paragraphs open with an indent; else it is not, and only after a
  numbered paragraph is that noted; and a paragraph that no
  number, indent, space or short line sets apart is read into the one above;". (5) In the list
  of merged changes, add "affidavit reader govdoc-pdf/6, footnote marks written as superscript
  characters and cut sentences (#384)".
