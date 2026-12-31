## 2026-12-24: The audit reads a large phone's records once (#393)
- Changed: speed only; the evidence found, its order, the records shown with it and every verdict
  stay the same. The audit's search (`core/audit/retrieval.py`) read every message in the case for
  each statement it looked up. It now keeps them in memory in rank order for one audit
  (`core/audit/record_index.py`), notes once which records hold each keyword, and walks only the
  records of the people a claim names. The copy is dropped when the audit ends or fails or a case
  is locked, and made again if a file is imported or removed; it is never written to disk or to the
  case. Identity links are still read from the case for each search. The retriever's version does
  not change (0.4.1), because no result does.
- Where: main (#393, merged 2026-12-29)
- Verified: on a synthetic phone of 200,000 messages and 20,000 calls, 2026-12-29, 4-core cloud
  Linux container, one run each, #394's code with and without this change: the audit of 23 claims
  without a model took 277 s before and 39 s after, encrypted 336 s and 70 s; peak memory 369 to
  537 MB, encrypted 412 to 588 MB. In proportion, 100 claims would take about 3 minutes, encrypted
  about 5 (not run).
  Same results, same two versions: full audits of the v5, Android 13 and iOS 15 development phones
  replayed from stored model answers, every stored row the same but the random build id; all 1,142
  searches of the 273 development claims (of 663) that have stored assumptions; the signed cases
  case01 and case03 to case06, every stored row and prediction; 18,750 random searches.
  Now tests: 2,000 random searches on 100 random phones against a copy of the old search
  (`tests/retrieval_reference.py`), with approximate dates and both spellings of a Skype account;
  an audit of case01 with messages added while it ran, stopped, and started again; and a lock
  from another thread at each step of a search, after which no copy is kept.
- Open: Arsh's Mac is not measured yet (`python -m eval.large_phone`). Known limits at this
  size, on the same container: Gaps 4 to 5 s, and People 4.9 s in an encrypted case.
- Affects: performance
- Status doc: no change
