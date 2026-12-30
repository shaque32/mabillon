## 2026-12-30: The citation tracer reads a case an examiner has reviewed (0.12.2)
- Changed: a report is read after the examiner's review, and the tracer refused every page a
  decision changes. It now works these out from the case's own review rows, verdict rows and log
  entries, and holds the pages to them:
  - who decided each record, what, why and when, every earlier decision under it, and a record
    opened again (`read_decided.py`, new, and `read_record.py`);
  - what each decision does to the parts of a claim, its verdict beside the record, the next step,
    and the lines on a count that lost records to a dismissal (`count_left.py`, new);
  - verdicts confirmed and set by an examiner, their notes, answers to a claim's closest records,
    and withheld notes acknowledged;
  - how many records, claims and questions are left on Case, Case overview, Claims, each claim and
    the report, counted from the rows.
  Its rules now keep one order whichever module is imported first (one test file could change
  which rule read a part). The report's mark on a record the challenge step found is read too.
- Where: local only
- Verified: 2026-12-30, cloud container, $0, no model call. `tests/test_fidelity_reviewed.py` reviews the
  synthetic case01 (accept, dismiss, reopen, run the verdicts again, confirm, two overrides), reads
  every page kind, and plants 37 faults in the review, each named. Reviewed copies of the three
  public phone cases (Android 13, iOS 15, v5): only the faults listed under Open. The same
  cases before a review: the same findings as 0.12.1, line for line.
- Open: product faults a trace of a reviewed case names until their fixes land: "Next needing you"
  passing over claims that still wait; a verdict set by an examiner where a check had failed prints
  the check's internal note; the faults 0.12.1 lists. Not read, so a trace fails there: the pages
  between a decision and the verdicts being run again, a defense lawyer's or the AI reviewer's
  decisions, a flagged label, a decided record labeled irrelevant, a claim the second run skipped,
  and two readings of an open claim. An Excel report's places are still not read.
- Affects: none (evaluation only)
- Status doc: pending: in the version list, the citation tracer's version becomes 0.12.2.
