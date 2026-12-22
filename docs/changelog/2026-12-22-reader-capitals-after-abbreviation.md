## 2026-12-22: The affidavit reader keeps a last line in capitals after an abbreviation (govdoc-pdf/5) (#365)
- Changed: a paragraph whose last line is in capitals ("EDT.", "DIAZ.") lost that line when the
  line above ended in an abbreviation ("at 3:03 p.m.", "from Mr."): the reader took the
  abbreviation's full stop for the end of the sentence and stored the last line as a paragraph
  of its own, so a claim could lose its time zone or a person's name. A closed list of
  abbreviations (a.m., p.m., dotted letters such as U.S. and single initials, titles, Jr. and
  Sr., No., company forms, vs.) no longer ends the sentence before a line in capitals that
  itself ends with a full stop, on one page and across a page break (`_caps_run_on`,
  `core/ingest/govdoc.py`). A join across a page break still carries the note to check the
  printed pages. Found by the validation overseer.
- Where: PR #365
- Verified: 41 new layout tests, 26 of them failing on main 18aea6c, the rest controls that
  must stay split. Every stored paragraph of 15 open public and synthetic documents (2,470
  rows), old reader against new: one change, the v5 public-image affidavit's paragraph 76,
  which main cut to "arrived at 3:03 p.m." and which now keeps "EDT."; later paragraphs of
  that document only move up one place in the count. Full tests 15,584 passed and make eval
  unchanged from main in the cloud container, 2026-12-22.
- Open: a line in capitals with no full stop ("EDT" alone) still starts a paragraph, because
  that is how a heading looks. A heading in capitals that does end with a full stop, straight
  after a line ending in an abbreviation and with no blank space above it, is now read into
  the paragraph before it. When a page breaks between two sentences of one numbered paragraph,
  or after an abbreviation with a line in ordinary letters next, the rest is still stored as a
  new unnumbered paragraph. A document imported with govdoc-pdf/4 keeps its stored paragraphs;
  importing it again is refused if they differ.
- Affects: capabilities (claims proposed from an affidavit, and what the claim page quotes)
- Status doc: pending: the version list before section 1, "government document reader `govdoc-pdf/4`
  (`core/ingest/govdoc.py`, #300)" becomes "`govdoc-pdf/5` (`core/ingest/govdoc.py`, #300,
  #365)"; in section 9, "(govdoc-pdf/4, #300)" becomes "(govdoc-pdf/5, #300; a last
  line in capitals after an abbreviation such as p.m. or Mr. stays in its paragraph, #365)".
