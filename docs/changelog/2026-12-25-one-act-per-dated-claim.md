## 2026-12-25: A date or a call's length is read only when the whole claim is a known plain sentence
- Changed: filler 37 to 39 (`core/audit/plain_sentence.py`, new; `core/audit/own_date.py`,
  `core/audit/own_length.py`) and the time check 1.6.5 to 1.6.6. Five reviews each named one more
  word that stood between a date and another act: "DIAZ called on June 2 and REYES wrote",
  "texted DIAZ with pictures he took on June 2", "called DIAZ and spoke for two minutes with
  ORLOV". Read as the act's own, such a date or length contradicted a true claim. A list of such
  words always misses some, so the lists are gone:
  - `plain_sentence.py` writes out the sentences code reads, from the first word to the last:
    one act of the named parties, its quote, its app and its times, with the date first or last
    ("On June 2, 2026, at 9 p.m., REYES texted DIAZ ...", "REYES called DIAZ on WhatsApp on
    June 2, 2026", "The call from REYES to DIAZ was placed on ..."). A claim with any other
    word leaves the date and the length unread, so no check tests them, and names the word that
    stopped it. A message's words may be any words; words said on a call are no message's, so a
    call beside a quote stays unread.
  - A length is read only in the places such a sentence has for its call's length ("called Y
    for two minutes", "a call of two minutes", "that lasted", "The call lasted"), and only when
    everybody the claim names, by name, number or handle, is one of the call's two parties.
  - Everybody and every place such a claim names must be a person, a phone, an account, an app
    or a defined event of the case. "On June 2, the FBI received the message (quote) from
    REYES" is a plain sentence, and June 2 is the FBI's day. "Mrs. REYES" is not taken for
    REYES. A saved contact the claim names must be in a tested record.
  - Some plain sentences tell something no check reads, and stay unread: a reply to a quoted
    message, "did not contact" (one way), "no further contact", "no voice contact", "told him
    by phone", "did not send (quote)", "two more messages", a voicemail's length. Each came out
    Contradicted on a true claim, most of them since before this PR.
  - In one sentence free words are allowed: "REYES's June 2 message, (quote), told DIAZ that
    ...". They may hold no other date and no other quote.
  - "Called for less than a minute" was Contradicted by a call logged at 0 seconds. It stays
    open.
- Where: PR #394
- Verified: `tests/test_own_date_and_length.py`, `tests/test_assumption_filler.py`,
  `tests/checks/test_unit.py`. Two independent reviews wrote several hundred sentences each to
  break it, end to end on made-up logs; what they found wrong is fixed and tested, and neither
  got a false claim Supported. New random sentences drawn from the list itself: with a word from
  outside it put anywhere, 0 of 3,270 read; with a second act joined on in seven ways, 0 of 2,296
  read. The reviews' 154 sentences about dates: none decided wrongly. Free replay (no model call,
  cloud container, 2026-12-25): 663 claims, no verdict moved, and with a perfect examiner the
  same 92 come out right and none wrong; 181 signed claims and the eval, the same; the four
  phones imported again, none wrong. These claims shaped the change, so this is regression
  evidence.
- Open: the cost. A plain claim in words not on the list is not tested at all and stays Unproven:
  "used the phone to call a lawyer at (number)", "shared a note", "both phones show the call",
  "Contact between them began on June 2". A sentence that tells two acts is not tested either. In
  the replay 38 of 663 claims are no longer tested that filler 37 tested, none of them decided
  before, and the synthetic affidavit loses one (¶6.2). Still arguable: "REYES told DIAZ,
  (quote)" is read as written words, also where they may have been spoken. The tests of the later
  guards run with this rule off (`any_date_or_length`), so each guard still holds alone.
- Affects: capabilities (fewer claims are tested, and some wrong answers are gone); no privacy or
  performance change; no customer-facing claim change.
- Status doc: pending: section 2, filler 39 "a date and a call's length are read only when the
  whole claim is one of the plain sentences the code writes out and names only people, phones,
  accounts and apps of the case, and a length only between the call's two parties; otherwise the
  claim stays Unproven", and time check 1.6.6 "a call logged at 0 seconds never contradicts a
  claim that gives only a longest length".
