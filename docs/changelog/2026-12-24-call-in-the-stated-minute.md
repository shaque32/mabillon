## 2026-12-24: the caller check reads the call that began in the stated minute (caller 1.2.0)
- Changed: "at about 11:54 a.m." is searched as 11:46 to 12:02, and when calls went both ways in that
  range the caller check stayed open. Now, when the claim states one minute with "about",
  "approximately" or "around", and a call between the two sides began in it, and no other call
  between them, or that may be, began in the minute before or after it or has no usable time:
  placed as claimed, the check passes on that call; placed the other way, the check stays open and
  `nearest_record` 1.1.0 names the call for an expert to confirm (rule 1c), with every call in the
  range that was placed as claimed beside it, and every one the caller
  check does not rule out, since the claim may mean one of those. Nothing is named when a call
  between them of another length, or on another app, began in that minute or the one beside it. A minute that
  ends in 0 or 5 may be rounded, so it is not read this way; nor is a time without "about", a range or
  two times. "May be" covers every call the check holds open today: no side stored, one side only,
  another spelling of a number, one line that may be named twice, no recorded length, a direction
  that is not read. The rule is the one Arsh signed on 2026-12-24 (rules draft 3, written against
  caller 1.0.1); the last three check versions added two kinds of held calls, and they count too.
- Where: branch (not merged)
- Verified: tests/checks/test_stated_minute.py. Random logs: 20,000 small logs in 4 seeds against a
  separate reading of the raw rows, 0 different. Replay of 663 development claims: the caller check
  now passes on 2 claims (both signed Supported) and names a near miss on 4 (all signed
  Contradicted); no verdict moved by the tool alone. No near miss on a claim that is not signed
  Contradicted, on those phones or the signed synthetic cases. `make eval` numbers unchanged.
- Open: the claims this was measured on were made by flipping a true call's direction, so they
  cannot show how often a claim means another call in the range; that is why a call placed the
  other way never decides alone. A pass still needs an expert's or counsel's accepted support when
  the claim rests on whose phone it is (rule 3c'').
- Affects: capabilities (a check result, and a near miss that needs an expert)
- Status doc: pending: checks caller 1.2.0 and nearest_record 1.1.0
