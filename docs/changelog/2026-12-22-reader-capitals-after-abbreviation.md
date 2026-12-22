## 2026-12-22: The affidavit reader keeps a last line in capitals after an abbreviation (govdoc-pdf/5) (#365)
- Changed: a paragraph whose last line is in capitals ("EDT.", "DIAZ.") lost that line when the
  line above ended in an abbreviation ("at 3:03 p.m.", "from Mr."): the reader took the
  abbreviation's full stop for the end of the sentence and stored the last line as a paragraph
  of its own, so a claim could lose its time zone or a person's name. Now a line in capitals
  that ends with a full stop stays in the paragraph in two cases. (1) After Mr., Mrs., Ms., Mx.
  or vs., when the line is a name: any single-letter initials, then one word ("DIAZ.", "J.
  DIAZ."). (2) After any other abbreviation the reader knows (ranks and professional titles such
  as Det. and Dr., a.m., p.m., dotted letters such as U.S. or a single initial, Jr., Sr., No.,
  company forms), when the line above was full, so the next word would not have fitted, and the
  line in capitals is one word. In both, that word must not be on the reader's list of heading
  words ("FACTS.") or be a heading's number or letter ("V.", "II."). A line after a lettered
  name ("Attachment A.", "Room B.") stays apart, and so does a numbered heading ("14. ...", "II.
  ...", "C) ...") after either group. Whatever follows the joined line starts a paragraph of its
  own. The same rule reads a page break, where the join carries the note to check the printed
  pages (`_caps_run_on`, `_wrapped`, `core/ingest/govdoc.py`). Found by the validation overseer;
  the Dr., rank and heading cases by the Claude duet.
- Where: PR #365
- Verified: 302 new layout tests, 53 of them failing on main 18aea6c, the rest controls. One
  test crosses every title and abbreviation in the reader's own lists with 24 headings, after
  short and full lines, on one page and across a break: none joins. The overseer's probes of
  drawn layouts (Times, Helvetica, Courier; one page and across a break): 0 of 3,840 controls
  joined, 0 of 1,728 headings after a full line joined, and 3,840 of 4,160 wrapped lines kept
  whole (the other 320 are all "Phone No." / "A.", see Open). Every stored paragraph of 15 open
  public and synthetic documents (2,470 rows), old reader against new: one change, the v5
  public-image affidavit's paragraph 76, which main cut to "arrived at 3:03 p.m." and which now
  keeps "EDT.". Full tests 15,847 passed and make eval as on main in the cloud container,
  2026-12-22.
- Open: still cut off, as on main: two or more words in capitals after an abbreviation ("Mr." /
  "HERRERA DIAZ.", "p.m." / "EASTERN TIME."), a name with an initial after anything but Mr.,
  Mrs., Ms., Mx. and vs. ("Sgt." / "J. DIAZ."), a last word that is also a heading word
  ("RECORDS.") or a lone letter or roman numeral ("Phone No." / "A."), and a line in capitals
  with no full stop ("EDT" alone). New here: a one-word heading that is not on the reader's list
  joins the paragraph above when it ends with a full stop, has no blank space above it or opens
  a page, and follows Mr., Mrs., Ms., Mx. or vs. (there also with a single letter before it, "A.
  RESIDENCES.") or a full line ending in another abbreviation. The full-line test is a layout
  estimate. When a page breaks between two sentences of one numbered paragraph, or after an
  abbreviation with a line in ordinary letters next, the rest is still stored as a new
  unnumbered paragraph. A document imported with govdoc-pdf/4 keeps its stored paragraphs;
  importing it again is refused if they differ.
- Affects: capabilities (claims proposed from an affidavit, and what the claim page quotes)
- Status doc: pending: the version list before section 1, "government document reader
  `govdoc-pdf/4` (`core/ingest/govdoc.py`, #300)" becomes "`govdoc-pdf/5`
  (`core/ingest/govdoc.py`, #300, #365)"; in section 9, "(govdoc-pdf/4, #300)" becomes
  "(govdoc-pdf/5, #300; a last line in capitals after an abbreviation such as p.m. or Mr. stays
  in its paragraph, #365)".
