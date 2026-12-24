## 2026-12-24: Claim pages and the report open faster on a large phone (#PRNUM)
- Changed: speed only; no result, page, report or bundle changes. (1) Name and quote matching
  (`core/restore/match.py`) rules a message out on a quick fold of its text (`core/restore/fold.py`
  `folded_text`) and folds with positions only the messages that hold the words; where a quote was
  found is kept with that index, so opening the page again does not search again. All of it stays
  in memory, never on disk or in the case, and goes when the case is locked, as before. (2) "Other
  explanations" (`core/hypotheses/explain.py`) reads the records between a claim's people from the
  side with the fewest messages, reads a phone's records only for the days a claim needs, and reads
  shared people once per page or report. The audit's challenge step and the bundle check use the
  same code. (3) `mabillon export-bundle` and `verify-bundle` printed nothing for minutes on a
  large case, so they looked frozen; they now name the stage and say every 10 seconds that they are
  still working. (4) `python -m eval.large_phone` builds a synthetic phone of 200,000 messages,
  20,000 calls and 3,000 people in a temporary folder and prints how long the pages, the report and
  the audit take, plain and encrypted. No model, key or network; not part of `make check`.
- Where: PR #PRNUM
- Verified: on that phone, one step at a time in a fresh process, 2026-12-24, 4-core cloud Linux
  container, first / second opening in seconds. Plain: untested claim
  41.0 / 1.0 to 3.6 / 0.5; tested claim 40.4 / 2.7 to 3.3 / 0.9; Selection 38.7 / 4.6 to 8.8 / 5.9;
  report 72.7 / 38.1 to 25.3 / 19.7; peak memory 1,133 to 411 MB. Encrypted: untested claim 37.3 /
  2.4 to 4.2 / 1.7; tested claim 47.0 / 5.2 to 6.1 / 2.6; Selection 60.9 / 9.0 to 11.3 / 7.8; report
  114.7 / 60.6 to 46.5 / 47.8; peak memory 1,150 to 435 MB. Single runs; repeats moved by up to a
  fifth.
  Same results, old code (`eca1268`) against new: every search and every explanation for the 663
  development claims; every page, report and bundle, byte for byte, of the v5, Android 13 and iOS 15
  development phones and synthetic case01 (2,003 pages, 8 bundles; clock, form token and build id
  held fixed); every claim page, main page and the report of the large phone itself. Property tests
  hold the quick fold equal to the full one on random text and on every character of the basic
  plane, and the shared and by-day reads equal to reading every record.
- Open: an encrypted case's claim page is still over the 3 s then 1 s aimed for on that
  container. Arsh's Mac is not measured yet (`python -m eval.large_phone`). Selection, Timeline, Gaps and
  People still take several seconds at this size, and bundle export and check minutes: accepted
  limits. The audit's own search is a separate change.
- Affects: performance
- Status doc: no change
