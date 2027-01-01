## 2026-12-31: Documents that said more or less than the code does (#428)
- Changed: documents only, no code.
  - Sixteen sentences in the README, METHODS, ONE_PAGER, PILOT_ONBOARDING and SECURITY_PRIVACY, in
    the wording Arsh approved on 2026-12-30, each read again against the code this merges into: which
    files are read and on what they were tested, where the AI runs, near misses, disputed counts and
    the phone's time zone, who can accept or override, and what is published about accuracy and time.
    Two had stopped being true (the zone a document states now comes first; times for one synthetic
    case are published); Arsh approved their corrected wording on 2027-01-01.
  - ARCHITECTURE: every model job runs on the case's model; no embeddings, translation or Tauri
    screen; iLEAPP and ALEAPP input; what counsel's acceptance does; no automatic move to the local
    model. docs/demo.md: the measured case01 times.
  - IMPORT_CHECK_RUN names `leapp.device.zone_spans` among the coverage facts that bear on verdicts.
  - PRODUCT_STATUS: the pending edits of thirteen entries applied. Line numbers that every change
    moves are replaced by the names of the functions they meant.
- Where: PR #428
- Verified: each statement read against the code; versions read from their constants. The tests that
  read these documents pass. No model run, no timing re-measured.
- Open: docs/MERGING.md lines 4 and 8 still name Greptile as the last review; new wording waits for
  Arsh, with seven small corrections on customer pages. PRODUCT_STATUS keeps the test and eval
  figures of the runs it names; none was run again for this change.
- Affects: customer-facing claims (corrected wording, no new claim)
- Status doc: no change
