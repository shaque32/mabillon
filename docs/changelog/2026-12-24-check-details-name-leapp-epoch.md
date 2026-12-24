## 2026-12-24: A check's detail says what LEAPP's bare time number is
- Changed: Since `leapp` 0.4.3 (#369) a time's raw value is the number LEAPP wrote, and the report
  and the app write "(UTC epoch seconds)" beside it. `local_str` (core/audit/checks/_common.py) did
  not, so the time, weekday, caller and absence checks' details and the alternative explanations
  printed "(printed 1706799845)", a number no reader can take for a time. They now print "(printed
  1706799845 (UTC epoch seconds))". Found by the Claude review of #369; its own PR because #369
  does not change the checks.
- Where: PR #392, with citation tracer 0.6.0
- Verified: a LEAPP test that fails without the change. The free replay of the 663 stored claims
  moves nothing and changes no printed line (those cases were imported before `leapp` 0.4.3).
- Open: a case imported before `leapp` 0.4.3 keeps its old raw value, which says "(LEAPP UTC epoch)"
  itself, so its lines stay as they were.
- Affects: capabilities none (wording of a check's detail and of an alternative explanation, on
  LEAPP imports only); verdicts, privacy and performance none.
- Status doc: no change
