## 2026-12-25: Two days are not one range, and the words beside a date or a length count
- Changed: filler 34 to 35 (`core/audit/touching_words.py`, new; `_check_days` and `duration_range` in
  `core/audit/assumption_filler.py`). Three faults, all on main before this change:
  - "On March 17 and March 24, 2026, PETROV and REYES exchanged 4 WhatsApp messages" was read as the
    eight days from one to the other. A true claim was said Contradicted, with no reviewer, by a
    message on a day between, and a claim with nothing on either day passed its check. Two days are
    now one range only where the claim writes one ("between", "from", "to", a dash). Days in a row
    ("March 18 and 19") are one range for a count or an absence.
    A record on two such days waits for the examiner too, since a record on one of them would pass it
    (before, that range was read: `test_coderabbit_on_22b0736_a_second_date_no_range_covers_is_read`
    expects the examiner's assumption now).
  - "Every day but March 21", "except on March 21" and "the week of March 21" were read as March 21.
  - "A maximum of two minutes", "two minutes tops" and "half of two minutes" were read as two minutes.
  - The last two were lists of words to refuse, which always miss some. They are now short lists of
    the words that may stand beside a date, a month or a call length and leave it as it is. Any other
    word there and code does not read it: the claim stays Unproven, and the reason names the word. The model's
    own time range is held to the same rule.
- Where: local only; goes on top of rules 0.11.0 and the change of the same date set
- Verified: `tests/test_touching_words.py`. The second reader's scripts that found the faults: no
  such claim is decided. Free replay (no model call, cloud container, 2026-12-25): 663 claims, no
  verdict changes, and 181 signed claims, the same. These claims shaped the change, so this is
  regression evidence.
- Open: "on or about March 13" was read as March 13, so a message sent on March 12 said the claim
  Contradicted with no reviewer. No check reads it now and the claim stays Unproven, also when the day
  is right. Affidavits often write it, so an assumption an expert can accept for it is the next step.
  "On March 18, 19 and 20" is not read (it was not before). A plain claim with an unusual word beside
  its date stays Unproven, on purpose.
- Affects: capabilities (fewer claims are tested, and some wrong answers are gone); no privacy or
  performance change; no customer-facing claim change.
- Status doc: pending: section 2, filler 35 "a date or a call length is read only when the words beside
  it leave it as it is; two separate days are never read as one range".
