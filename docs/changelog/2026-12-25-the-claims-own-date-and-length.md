## 2026-12-25: A date or a call length is read only when it is the claim's own
- Changed: filler 36 to 37 (`core/audit/own_date.py` and `core/audit/own_length.py`, both new;
  `_check_days`, `check_window`, `duration_range` and the zone words in
  `core/audit/assumption_filler.py`; `core/audit/touching_words.py`). Found by a fresh review of
  PR #394, by reading random sentences against made-up logs:
  - A date that belongs to something else was read as the day of the act. "After the date of June
    2" was Supported by a message of June 2, with no reviewer, and "on the phone seized on June 2"
    contradicted a message of June 5. The words before a date must now be only a time, or a clause
    made of a short list of plain messaging words, names, numbers and quotes. "After", "before",
    "beginning in", "in reply to", a reported act, or any word not on the list means code does not
    read the date. A sentence that opens by setting its act beside something ("Weeks from the call on
    June 2") or gives the date to another clause ("Although Owner called on June 2, REYES wrote") is
    not read either.
  - A length that is not the call's was read as the call's ("which rang for two minutes", "hung up
    after two minutes"). It must now stand directly beside the word for the call or the talking.
  - "June 2, 2026, Pacific time" (after a comma, or "in Pacific time") was read in the phone's own
    zone. The zone is read now. "At 9:07 p.m., CT called" names a person, not a zone, and "9:07 p.m.,
    CT," may be either, so that time is not read; nor is one "UTC+3" or "BST" follows after a comma.
    Filler 39 reads or refuses the zone after a time without dots too ("9:07pm, UTC+3", "9:07pm CT"):
    it was passed over, and the time read in the phone's own zone.
  - "Just over ten seconds" contradicted a call of 13 seconds. The room beside a short length is
    now at least 10 seconds.
  - "On June 2 and until his arrest", "June 2 as well as June 5" were read as June 2 alone.
- Where: PR #394
- Verified: `tests/test_own_date_and_length.py`. Random sentences against made-up logs: 30,000
  with a date and 2,500 with a length, none wrong; the same date script
  gave 203 wrong of 600 before this change. Free replay (no model call, cloud container,
  2026-12-25): 663 claims, no verdict changes, and 181 signed claims, the same. These claims shaped
  the change, so this is regression evidence.
- Open: a plain claim with an unusual word before its date stays Unproven, on purpose ("texted
  about the car on June 2": the date may be the car's). A made-up sentence tests only the wordings
  its author thought of.
- Affects: capabilities (fewer claims are tested, and some wrong answers are gone); no privacy or
  performance change; no customer-facing claim change.
- Status doc: pending: section 2, filler 37 "a date is read as the day of the act, and a length as
  the call's, only when the claim's words tie them together; otherwise the claim stays Unproven".
