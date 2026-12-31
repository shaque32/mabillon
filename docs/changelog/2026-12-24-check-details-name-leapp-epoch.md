## 2026-12-24: A check's detail says what LEAPP's bare time number is
- Changed: Since `leapp` 0.4.3 (#369) a time's raw value is the number LEAPP wrote, and the report
  and the app write "(UTC epoch seconds)" beside it. `local_str` (core/audit/checks/_common.py) did
  not, so the time, weekday, caller and absence checks' details and the alternative explanations
  printed "(printed 1706799845)", a number no reader can take for a time. They now print "(printed
  1706799845 (UTC epoch seconds))". Found by the Claude review of #369; its own PR because #369
  does not change the checks. Wording only, so each takes a patch version: time 1.6.2, weekday
  1.2.2, caller 1.1.2, absence 1.3.2 and alternatives (`core/hypotheses/explain.py`) 1.2.2. The
  report's own sentences are the same, so its version is too; it lists those of the parts.
- Where: main (#392 via #394, merged 2026-12-29)
- Verified: a LEAPP test that fails without the change. The free replay of the 663 stored claims
  moves nothing and changes no printed line (those cases were imported before `leapp` 0.4.3).
- Open: a case imported before `leapp` 0.4.3 keeps its old raw value, which says "(LEAPP UTC epoch)"
  itself, so its lines stay as they were.
- Affects: capabilities none (wording of a check's detail and of an alternative explanation, on
  LEAPP imports only); verdicts, privacy and performance none.
- Status doc: applied 2026-12-31
