## 2026-12-22: The affidavit reader keeps a last line in capitals after an abbreviation (govdoc-pdf/5) (#365)
- Changed: a paragraph whose last line is in capitals ("EDT.", "DIAZ.") lost that line when the
  line above ended in an abbreviation ("at 3:03 p.m.", "from Mr."): the reader took the
  abbreviation's full stop for the end of the sentence and stored the last line as a paragraph
  of its own, so a claim could lose its time zone or a person's name. Now a line in capitals
  that ends with a full stop stays in the paragraph after a title that never ends a sentence
  (Mr., Det., vs.), and after a.m., p.m., dotted letters (U.S., a single initial), Jr., Sr.,
  No., company forms and titles with a second sense (Dr. is also Drive) when the line above was
  full, so the next word would not have fitted. After any of them a numbered heading
  ("II. PROBABLE CAUSE.", "14. THE PHONES.") stays apart, and so does a line after a lettered
  name ("Attachment A.", "Room B."). A lettered line ("B. THE SEARCH.") stays apart too, except
  after a title, where the letter is an initial ("from Mr." / "J. DIAZ."). The same rule reads
  a page break (`_caps_run_on`, `_wrapped`, `core/ingest/govdoc.py`), where a heading after such
  a last line now stays apart too, and the join carries the note to check the printed pages.
  Found by the validation overseer; the Dr. case by the Claude duet.
- Where: PR #365
- Verified: 93 new layout tests, 38 of them failing on main 18aea6c, the rest controls. The
  overseer's probe of 5,120 drawn layouts (Times, Helvetica, Courier; one page and across a
  break): 0 wrong. Every stored paragraph of 15 open public and synthetic documents (2,470
  rows), old reader against new: one change, the v5 public-image affidavit's paragraph 76,
  which main cut to "arrived at 3:03 p.m." and which now keeps "EDT.". Full tests 15,636
  passed and make eval as on main in the cloud container, 2026-12-22.
- Open: a line in capitals with no full stop ("EDT" alone) still starts a paragraph, because
  that is how a heading looks. An unnumbered heading in capitals that ends with a full stop
  ("PROBABLE CAUSE."), at the same line pitch or at the top of a page, still joins the
  paragraph above in two cases: straight after a full line that ends in p.m. or another
  abbreviation that needs one, or after any line that ends in a title such as Mr. The full-line
  test is a layout estimate. When a page breaks between two sentences of one numbered
  paragraph, or after an abbreviation with a line in ordinary letters next, the rest is still
  stored as a new unnumbered paragraph. A document imported with govdoc-pdf/4 keeps its stored
  paragraphs; importing it again is refused if they differ.
- Affects: capabilities (claims proposed from an affidavit, and what the claim page quotes)
- Status doc: pending: the version list before section 1, "government document reader
  `govdoc-pdf/4` (`core/ingest/govdoc.py`, #300)" becomes "`govdoc-pdf/5`
  (`core/ingest/govdoc.py`, #300, #365)"; in section 9, "(govdoc-pdf/4, #300)" becomes
  "(govdoc-pdf/5, #300; a last line in capitals after an abbreviation such as p.m. or Mr. stays
  in its paragraph, #365)".
