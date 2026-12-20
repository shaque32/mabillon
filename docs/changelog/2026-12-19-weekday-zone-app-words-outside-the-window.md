## 2026-12-19: A weekday, zone or app word no row reads keeps the claim's event (#332)
- Changed: assumption filler 23 to 24 (`core/audit/assumption_filler.py`; 23 is #312, a later lander renumbers). The
  validation overseer's real-path probe on #312 (162406d, case03, a scripted time row in the
  phone's zone, no weekday row, no app) found five wordings code-SUPPORTED on the time row
  alone, on main as well: "..., a Friday" and "on a Sunday night, ..." (March 9, 2026 is a
  Monday), "... March 9, 2026 Pacific time", and "had a messaging app call" (the row is the
  native call log). Message claims behave the same: "On March 7, 2026, a Friday, ORLOV texted
  DIAZ ..." passed its sender and time rows. Now each of these, written outside the kept
  window, is a word no check reads, so the claim keeps a code-made core event
  (`_weekday_zone_app_words`):
  One rule frees a word, for weekdays and zones alike: a word is freed only where a check
  reports reading it, never on a guess that one does (Arsh's whole-class rewrite on #332,
  2026-12-20, after Claude duet rounds on a17aa71, 1af1b61, 2e4dc27 and 5557d06 each found a
  new way the guess and the check disagreed):
  - a weekday is freed only at a span `_weekday_judgements` (the comparison inside
    `weekday_mismatch`) reports comparing with its date and finding right, run on the claim
    as written, as `check_window` reads it, with no year from the paragraph (a date with its
    own year only). A weekday it skips, for any reason, stays a word and the claim keeps its
    event: "Wednesday, records show March 9, 2026" (the words between were blanked in the
    filler's own reading, so the weekday passed though the check never compared it),
    "Wednesday, March 9" with a paragraph naming 2025 and 2026, white space the check does
    not join, or a weekday row's quote. Where NFC would change the claim's text, no weekday
    or zone is freed (the offsets would not line up; safe side);
  - a time zone (US, UTC, others, "... Time" names) is freed only at a span `written_zone`
    reports applying to a core window, run as `_window` runs it, on the claim as written
    (`_written_zone_spans`, `_zones_read`): inside that window's own words, or right after
    them when they give none ("March 9, 2026 (UTC)" after a window ending in the year puts the
    range in UTC). A window whose words stop before the year ("at about 11:40 p.m. on March 9")
    reads no zone after the date, so "(UTC)" there is held (Claude duet on 1af1b61). "Eastern time" after a date is held too, even where it is the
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
    "app"). The report rule does not fit apps: no check reads an app word beside a call-log
    row, so this list stays as it was.
  A weekday or zone word these rules leave unread also stays a word in #312's sentence shape
  (`_DIRECTION_FREE_SHAPES_RE`), so such a claim fits no listed shape; one a row reads is part
  of the time frame (validation overseer, 2026-12-20). Overseer probe: 0 of 148 must-hold
  wordings fit a shape, the 7 controls do.
- Where: PR #332 (branch claude/project-thread-s9m04q), based on main after #312 merged.
- Verified: in the cloud container, 2026-12-19. tests/test_fill_weekday_zone_app.py: nine held
  wordings (seven calls, two texts) and four kept ones ("(UTC)" read after the date, a weekday
  before its date, two plain controls), plus a test that no zone is read inside a word
  ("least", "SUBJECT"); ten fail before the change. Run 9 commit: six more held lone-zone
  wordings, one kept ("..., Eastern." on the Eastern row) and a unit test of the window-zone
  exception; seven fail before it. Without the exception the 663 replay lost a13 D122 (S to
  U); "local" and "central" cost nothing there. Filler-area suite passes. Rewrite (2026-12-20):
  the invariant test reads each weekday through `unread_words` on the claim and
  `weekday_mismatch` on the same claim as `check_window` reads it, over 19 forms in upper and
  lower case; a parametrized test builds weekday, separator (0 to 3 characters of space, tab,
  line break, NBSP, comma, plus "records show" and others) and date with or without a year;
  case03 end to end: "records show"/"phone showed" for a call and a text, NBSP, each with a
  SUPPORTED control. Nine of these fail on 5557d06. Replay 663 vs 5557d06: 0 moves, 0 false;
  X6 and `make eval` the same; overseer real-path probe 0 findings. Free replay of
  663 stored claims (a13, iOS 15, v5, X6) against #312's 162406d: no verdict, tier or
  assumption change, 0 false. `make eval` the same.
- Open: an app's own name beside a call-log row ("had a WhatsApp call", `channels=["call"]`)
  is not held (Grok round 1 note; on #312's head too). A paragraph's single year no longer
  lets a weekday beside a date with no year go (lost decisions, safe side; none in the replay).
  "(UTC)" after the date is read, and on case03 the range then lands on another real call
  between the two (Call Log!8), so that wording still passes, correctly read. A zone name
  written as two capitalized words and "Time" ("Mass Time") is held as a zone (safe side).
  Abbreviated weekdays ("Fri.") are not judged against their date, so "Mon., March 9, 2026"
  is held (validation overseer probe on 7b95c2e; safe side).
- Affects: capabilities (fewer code-checked claims when such a word stands outside the
  window); no privacy or performance effect; customer claims unchanged.
- Status doc: pending: in the assumption filler section, set the filler to 24 and add "a
  weekday, a time zone or (beside a call row) an app word outside the kept window that no row
  reads keeps a core event".
