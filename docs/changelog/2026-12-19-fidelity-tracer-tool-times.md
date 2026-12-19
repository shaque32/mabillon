## 2026-12-19: Citation tracer 0.3.0 checks the times the tool stored, shown since #310
- Changed: #310 shows times the tool itself stored (an audit run's start, a file's import, an
  identity decision, flag and log times) in reading words, with the stored value as the hover
  title (ui/records.py stamp). The fidelity tracer (eval/fidelity/trace_citations.py, 0.2.0 ->
  0.3.0) read none of them, so a wrong one would pass. Now each such time's title must be a
  value the case stores (any at_utc or *_at_utc column, or a time inside an audit log entry's
  payload; never a record's ts_utc), and its words must read that value in UTC to the second.
  A title that is neither a record time nor a stored one is untraced. The fault planter
  (eval/fidelity/plant_faults.py) gains "tool-stored time one minute off" (title and words
  moved together). Test and validation code only: no product code, display or verdict
  changes.
- Where: branch claude/project-thread-burnig (PR pending)
- Verified: tests/test_fidelity_tracer.py (59; 3 new). Interim trace on main 199e05c (has #310
  and #326; free replays, $0, no model calls, cloud container, 2026-12-19): results in the PR.
- Open: the Audit log and Activity pages (where most stored times show) are not among the
  pages the fidelity runs render; the check applies there the same way once they are.
- Affects: no capability, privacy, performance or customer-facing claim; the fidelity
  validation's measure only.
- Status doc: no change
