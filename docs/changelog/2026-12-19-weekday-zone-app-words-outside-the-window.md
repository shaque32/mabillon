## 2026-12-19: A weekday, zone or app word no row reads keeps the claim's event (#332)
- Changed: assumption filler 21 to 22 (`core/audit/assumption_filler.py`; 21 is #303). The
  validation overseer's real-path probe on #312 (162406d, case03, a scripted time row in the
  phone's zone, no weekday row, no app) found five wordings code-SUPPORTED on the time row
  alone, on main as well: "..., a Friday" and "on a Sunday night, ..." (March 9, 2026 is a
  Monday), "... March 9, 2026 Pacific time", and "had a messaging app call" (the row is the
  native call log). Message claims behave the same: "On March 7, 2026, a Friday, ORLOV texted
  DIAZ ..." passed its sender and time rows. Now each of these, written outside the kept
  window, is a word no check reads, so the claim keeps a code-made core event
  (`_weekday_zone_app_words`):
  - a weekday, unless it stands right before a date ("Saturday, March 7, 2026"), whose weekday
    code already checks. "Right before" means the same thing in both places: any run of white
    space, a line break included, and `weekday_mismatch` now reads the whole text before the
    date, not its last 12 characters ("on Wednesday,\r\n March 9, 2026" passed; Claude duet
    on 1af1b61). The date must also carry its own year: `weekday_mismatch` judges a date with
    no year only when exactly one year is stated in the claim, the range's words and the
    paragraph, so with a paragraph that also named 2025, "spoke by phone on Wednesday, March
    9 at about 11:40 p.m." was SUPPORTED on the time row alone (March 9, 2026 is a Monday;
    Claude duet on 2e4dc27). A weekday beside a date with no year now keeps the event, also
    when one year is stated (a lost decision, safe side; none in the 663-claim replay). A
    weekday row does not free it: that row checks only the weekday
    inside its quote, so "On March 20, 2026, a Thursday, DIAZ wrote ... "lot on varick, sunday
    9pm", for Sunday, March 22, 2026." passed with one (Claude duet on a17aa71);
  - a time zone (US, UTC, others, "... Time" names), unless `written_zone` reads it for a core
    window: inside that window's own words or right after them, naming the zone they give
    ("March 9, 2026 (UTC)" after a window ending in the year puts the range in UTC). A window
    whose words stop before the year ("at about 11:40 p.m. on March 9") reads no zone after
    the date, so "(UTC)" there is held (it passed on DIAZ's 23:39 EDT call; Claude duet on
    1af1b61). The claim's own text no longer decides it (`_zones_read`). "Eastern time" after a date is held too, even where it is the
    phone's zone, since no code reads it. A lone zone word (Pacific, Mountain, Central,
    Eastern, Atlantic, Alaska, Hawaii, standard, daylight, zone, local, and the abbreviations
    such as PT, EST, PDT, UTC, GMT, HST) is held too, whatever follows it ("..., Pacific.", "in
    the Pacific zone", "Mountain"; overseer probe run 9 on ff6ed80). One exception: a lone
    region word (Eastern/ET, Central/CT, Mountain/MT, Pacific/PT, UTC/GMT) passes when every
    core window was resolved in that zone, so "8:41 a.m. Eastern" on an Eastern phone (a13
    D122, gold supported) keeps its check. "standard", "daylight", "zone" and "local" are
    always held;
  - beside a call row, an app word (app, application, messaging, messenger, platform, service,
    VoIP, internet, online, Wi-Fi, data), unless a row on an app stands beside it (`tests`
    "app").
  A weekday or zone word these rules leave unread also stays a word in #312's sentence shape
  (`_DIRECTION_FREE_SHAPES_RE`), so such a claim fits no listed shape; one a row reads is part
  of the time frame (validation overseer, 2026-12-20). Overseer probe: 0 of 148 must-hold
  wordings fit a shape, the 7 controls do.
- Where: PR #332 (branch claude/project-thread-s9m04q), stacked on #312.
- Verified: in the cloud container, 2026-12-19. tests/test_fill_weekday_zone_app.py: nine held
  wordings (seven calls, two texts) and four kept ones ("(UTC)" read after the date, a weekday
  before its date, two plain controls), plus a test that no zone is read inside a word
  ("least", "SUBJECT"); ten fail before the change. Run 9 commit: six more held lone-zone
  wordings, one kept ("..., Eastern." on the Eastern row) and a unit test of the window-zone
  exception; seven fail before it. Without the exception the 663 replay lost a13 D122 (S to
  U); "local" and "central" cost nothing there. Filler-area suite passes. Free replay of
  663 stored claims (a13, iOS 15, v5, X6) against #312's 162406d: no verdict, tier or
  assumption change, 0 false. `make eval` the same.
- Open: "(UTC)" after the date is read, and on case03 the range then lands on another real call
  between the two (Call Log!8), so that wording still passes, correctly read. A zone name
  written as two capitalized words and "Time" ("Mass Time") is held as a zone (safe side).
  Abbreviated weekdays ("Fri.") are not read as weekdays.
- Affects: capabilities (fewer code-checked claims when such a word stands outside the
  window); no privacy or performance effect; customer claims unchanged.
- Status doc: pending: in the assumption filler section, set the filler to 22 and add "a
  weekday, a time zone or (beside a call row) an app word outside the kept window that no row
  reads keeps a core event".
