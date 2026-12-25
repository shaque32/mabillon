## 2026-12-25: A date is read only when the claim tells one act, and a length only in a few shapes
- Changed: filler 37 to 38 (`core/audit/one_act.py`, new; `core/audit/own_date.py`,
  `core/audit/own_length.py`) and the time check 1.6.5 to 1.6.6. Found by an independent review
  of filler 37 with its own made-up sentences:
  - "DIAZ called on June 2 and REYES wrote ..." tested REYES's message on DIAZ's day, and
    contradicted it. A date is now read only when the claim tells one act. Sending and receiving
    one message count as one act, and so do a call and the talk on it. Between the date and the
    act, on either side, only plain words may stand: another verb, "that", "in which" or a second
    person's act leaves the date unread.
  - What somebody was or had is an act of its own ("On June 2 DIAZ was in Miami, and REYES wrote").
    When the act comes first, no "and", "then", "but" or "as" may lead to the date, and every word
    after the date must be plain too ("wrote ..., and on June 2 was in Miami").
  - The date of a heading or a cite is not the act's ("Report, June 2: REYES wrote", "(Exhibit 4,
    June 2)"). A date that stands alone before the colon or in the brackets is.
  - "Called for what a witness called two minutes" read two minutes as the call's length. A length
    is now read only in a few whole shapes ("called Y for two minutes", "the call lasted two
    minutes", "a two minute call with Y").
  - "During June 2", "throughout June" and "in the period from June 2 to June 9, inclusive" are
    read again. "During the trip of June 2" is not.
  - "On March 21, the day after the raid, REYES wrote" is read: those words only say where the date
    falls. "The day after DIAZ called" tells a second act and leaves the date unread. "Later that
    evening" and "in the month of June" are read too; "moments later" and "later that night" are
    not, since the act may fall past midnight.
  - "Spoke for two minutes and hung up", "lasted two minutes and ended at 9 p.m.", "its duration
    was two minutes" and "the two minute call was answered" are read as the call's length.
  - The date of a thing sent, received or answered is not the act's ("sent DIAZ the photo of
    June 2", "ORLOV's June 2 message", "a picture he took on June 2"), nor is a topic's with a capital ("called DIAZ about Court
    on June 2"). "Called DIAZ and spoke to ORLOV for two minutes" gives no length for the call to
    DIAZ. "Used WhatsApp to send" and "on June 2 to phone number ..." are read.
  - "Called for less than a minute" was Contradicted by a call logged at 0 seconds. It stays open.
- Where: PR #394
- Verified: `tests/test_own_date_and_length.py`, `tests/checks/test_unit.py`. The review's 154
  sentences about dates and 49 about lengths: none wrong. New random sentences against made-up
  logs: 15,000 with a date and 2,500 with a length, none wrong. Free replay (no model call, cloud
  container, 2026-12-25): 663 claims, no verdict moved, and with a perfect examiner the same 92
  come out right and none wrong; 181 signed claims and the eval, the same. These claims shaped the
  change, so this is regression evidence.
- Open: the cost. A claim that tells two acts is not tested at all, also where its date is plain:
  "On June 2, REYES wrote to DIAZ, and DIAZ never replied", or "the message of June 2, (quote),
  shows that ...". In the replay 25 of 663 claims are no longer tested (23 with an Unproven answer
  key, and 2 with a Contradicted one that were not decided before), and the synthetic affidavit
  loses one (¶6.2). Such a claim stays Unproven and names the word that stopped it. The tests of the later guards
  run with this rule off (`any_date_or_length`), so each guard still holds alone.
  Other plain ranges that stay unread, so their claims stay Unproven: "between the dates of", "over
  the period from", "in the time period from", "at various times between" and "from on or about".
- Affects: capabilities (fewer claims are tested, and some wrong answers are gone); no privacy or
  performance change; no customer-facing claim change.
- Status doc: pending: section 2, filler 38 "a date is read only when the claim tells one act, and
  a call's length only in a few plain shapes; otherwise the claim stays Unproven", and time check
  1.6.6 "a call logged at 0 seconds never contradicts a claim that gives only a longest length".
