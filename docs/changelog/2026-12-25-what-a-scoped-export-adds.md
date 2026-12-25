## 2026-12-25: Counsel's list holds the names an export adds, and a written bundle never ends as an error of nothing written
- Changed: three points from CodeRabbit's review of PR #380 (`core/bundle/export.py`,
  `core/bundle/verify.py`, `cli/main.py`):
  - The list `export-bundle` prints before `--confirm-counsel-reviewed` now gives each name and each
    quoted text of a left-out record that the bundle's report has to list. Counsel confirmed the
    export from a list that did not say them.
  - Bundle format 1.3.0 to 1.4.0, for the line in `withheld.jsonl` that holds them. A check that
    meets a line it does not know, in a bundle of another format, names the commit to verify with.
  - `export-bundle` exits 3, and says that the bundle was written, when its report could not show a
    claim. It exited 1, the same as when nothing is written.
- Where: PR #388, on top of PR #380
- Verified: `tests/test_record_words.py` and `tests/test_bundle.py`, on synthetic case01.
- Open: a Mabillon from before this one fails a scoped bundle that lists such a name and does not
  name the commit, since its code is fixed. A bundle without such a name still verifies there.
- Affects: capabilities (what the export list says, the exit code) and privacy (counsel now sees
  every name that leaves the case). No verdict, check or report text changes.
- Status doc: pending: bundle format 1.4.0 wherever 1.3.0 is given, and in the export's row "the list
  before the confirmation gives the names and quotes of left-out records the report has to list".
