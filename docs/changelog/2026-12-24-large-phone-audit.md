## 2026-12-24: The audit reads a large phone's records once (#393)
- Changed: speed only; the evidence found, its order, the records shown with it and every verdict
  stay the same. The audit's search (`core/audit/retrieval.py`) read every message in the case for
  each statement it looked up. It now keeps them in memory in rank order for one audit
  (`core/audit/record_index.py`), notes once which records hold each keyword, and walks only the
  records of the people a claim names. The copy is dropped when the audit ends or fails or a case
  is locked, and made again if a file is imported or removed; it is never written to disk or to the
  case. Identity links are still read from the case for each search. The retriever's version does
  not change, because no result does.
- Where: PR #393
- Verified: on a synthetic phone of 200,000 messages and 20,000 calls, 2026-12-24, 4-core cloud
  Linux container, one run each: the audit of 23 claims without a model took 378 s before and 48 s
  after, encrypted 472 s and 79 s; peak memory 502 to 536 MB, encrypted 541 to 586 MB. In
  proportion, 100 claims would take about 3.5 minutes, encrypted about 6 (not run).
  Same results: on main `55df629`, full audits of the v5, Android 13 and iOS 15 development phones
  replayed from stored model answers with and without this change, every stored row the same but
  the random build id. On `eca1268`: all 1,142 searches of the 273 development claims (of 663) that
  have stored assumptions, by record and rank, and the signed cases case01 and case03 to case06.
  Now tests: 2,000 random searches on 100 random phones against a copy of the old search
  (`tests/retrieval_reference.py`), and an audit of case01 with messages added while it ran,
  stopped, and started again.
- Open: Arsh's Mac is not measured yet (`python -m eval.large_phone`). Known limits at this
  size, on the same container: Gaps 4 to 5 s, and People 4.9 s in an encrypted case.
- Affects: performance
- Status doc: no change
