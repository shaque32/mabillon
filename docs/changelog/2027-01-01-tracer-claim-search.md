## 2027-01-01: The citation tracer reads the claim search (0.22.3)
- Changed: it reads what the claim search shows and what an examiner decides on it, on the claim's
  page, the list, the front page and the report: each part, record, quote and reason against the
  stored answer and the case, each search's count counted again, who decided what, what a part
  waits for or needs decided anew, and the verdict that follows (`read_search.py`, `search_log.py`,
  `search_counts.py`, new). A line of the search that no rule reads fails the trace.
  `plant_parts.py` (new) plants 31 kinds of fault in those lines, one at a time (`plant_faults.py
  --only search`). The result lists each search whose count only the audit log vouches for.
  Two gaps of 0.22.2 that Grok found on #428 are closed (`original_fields.py`): a person stored from
  a LEAPP row passed when their number was only part of the original's (5550002222 for +15550002222),
  and a LEAPP run on one file was read as a full extraction, which the importer no longer says.
- Where: local only
- Verified: 2027-01-01, cloud container, $0, no model call, stored answers, on an earlier head of
  #377 (9a6f466f). The practice cases of the public phones, iOS 15, Android 13 and v5, had 0
  mismatches each with the search on and a fixed rule's decisions on its parts. 50 of the stored
  answers (15, 23 and 12) came from older checks and were refused by that head's; they are listed,
  and five verdicts rest on one. 732 of the searches were counted again from the case; 27 are held
  to the audit log only. Of 31 kinds of planted fault in the search's lines, 1,116 of 1,116 were
  caught (12 of each on each case); a second session's own 40 kinds, written without reading these
  planters, 1,039 of 1,039 on iOS 15 on a still older head. The first runs missed four, which led to
  fixes; 80 more of the kind they had missed gave 79 of 80 on v5, the last being the limit under
  Open.
  The two gaps: tests in tests/test_fidelity_original_fields.py, two of which pass a wrong value
  without the fix; all 5,113 records of the v5 practice case still agree with their rows.
- Open: where a later version's checks refuse a stored answer, nothing in the case says why. The
  trace then holds the page to the stored answer, allows no decision on it, and lists the claim, and
  its verdict where that rests on the answer; that the refusal is right is not checked. If the same
  version took the answer, the line is a mismatch. A part that waits because the app took a word for
  a name nobody in the case has (one such word is "SANS") can lose that line unseen. Searches for
  people are held to the audit log only, and listed.
- Affects: none (evaluation only)
- Status doc: pending: in the version list, the citation tracer's version becomes 0.22.3.
