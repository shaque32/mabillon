## 2026-12-29: The writer of a quoted message is read from the claim (#404)
- Changed: a model's sender row is kept only when the claim's own words say that its party wrote the
  quoted words, and that nobody else did (filler 41, `core/audit/named_writer.py`). Code reads a
  closed list of forms: the name before the act ("DIAZ wrote ORLOV, (quote)"), "DIAZ's message
  (quote)", "a message from DIAZ", "(quote), wrote DIAZ", "by asking (quote), DIAZ meant",
  "DIAZ: (quote)". The sender code adds from the claim must pass the same reading. With any other
  wording no sender row is kept, so the quoted message cannot decide the claim.
  Before, "REYES, DIAZ asked, (quote)", "DIAZ said REYES stated (quote)" and "DIAZ replied to the
  message (quote)" could be supported by the wrong person's message, and "DIAZ and REYES wrote
  (quote)" by a message of one of them.
  An account the claim says its writer used ("DIAZ sent (quote) from (212) 555-0199",
  "DIAZ, using Kay R, wrote (quote)", "DIAZ (Kay R) wrote (quote)") must be that writer's by an
  expert's link, an owned phone or a row on who used it. A time row naming both no longer ties them.
  A number after "via", "on" or "at" must be the writer's or that of another person the claim names.
  Words that say only that two people were in contact ("DIAZ spoke with ORLOV, (quote)"), or that the
  quoted words were answered ("DIAZ replied to (quote)", "(quote), which DIAZ answered"), name no writer.
  Nor does a claim that denies it ("(quote) was not sent by DIAZ"). A message sent from another
  person's phone ("DIAZ sent (quote) from ORLOV's phone") is not tested by the sender's account.
  A row that reads only part of a quote ("(quote) later", "REYES wrote, 'DIAZ said (quote)'") names no
  writer, and words the claim quotes twice need the same writer both times ("DIAZ wrote (quote) and
  then (quote)" is one act). Before, somebody else's message of the same few words could contradict
  the claim. Such a claim was open for an expert to accept; with no other row it is now not tested.
  The testability step follows the filler (0.5.0), so a try made before is noted, not re-run.
- Where: PR #404
- Verified: `tests/test_named_writer.py`. Free replay (no model call, cloud container, 2026-12-30):
  663 stored claims and 181 signed ones, no verdict moved. 2,956 made-up claims with either side in
  the sender row: 0 wrong, the same 108 right ones supported.
  Twelve further lists of made-up claims by an outside review: 0 wrong verdicts (main: 5,314) and 14,410
  right ones (main: 15,621; the rest are now unproven, mostly wordings outside the list).
- Open: a true wording outside the list is not tested ("DIAZ informed ORLOV, (quote)"),
  nor is a quote repeated where the claim names no writer. "ORLOV and
  DIAZ spoke by phone, (quote)" names no writer: it was supported by a text message, and is now
  unproven.
- Affects: capabilities (fewer wrong "supported" and wrong "contradicted").
- Status doc: pending: section 2, filler 41: a quoted message is tied only to the person the claim's
  own words name as its writer. "Other versions": testability step 0.5.0 (filler 41: a repair's
  sender row must be the writer the claim's own words name).
