## 2026-12-26: Words "told" to somebody may have been said on a call (#399)
- Changed: filler 39 to 40.
  - "On June 2, REYES told DIAZ, (quote)" names no message and no app. When the typed words fail it
    (sent another day, or by somebody else) and the log holds a call in the claimed time that is or
    may be between the two, the claim is left untested and stays unproven, and the reason names the
    call: the words may have been said on it, and no record shows what was said. Before, it was
    contradicted. A call counts when its other side is blank, when it is on the same phone numbers
    in another app, when it was under way in the claimed time, or when it has no usable time. A call
    between two listeners, without the speaker, does not count. On a "group call", a call of any of
    them does, since a row names two people, and so does one whose row names nobody. "REYES said,
    (quote)" names one person, so any call of theirs, or on their phone, counts. With no such call,
    with an app or a word for a message in the claim ("told DIAZ on Signal", not "on a Signal call"
    or "on a group call"; "wrote to DIAZ"), or
    with the words typed that day, nothing changes (`core/audit/told_or_typed.py`).
    The testability step does the same (0.3.0 to 0.4.0; still off by default).
    An identity link decided after an audit makes verify-bundle say its tries were not re-run.
  - Such a claim's page and report say that typed words were found and do not fit, and that a call
    may hold the words, not "no record was searched". The next step, the label's second part and
    rule 3a's plain line now say "no check settles" the claim for every untested one (report
    0.54.2).
  - Everyone the import lists on a call counts, not only the first person it stores.
  - An export without the "records" part holds the call and the messages that reason names. The run
    stores their ids beside the reason (`not_tested_records` in the audit log); they are never read
    out of its words, which may repeat a refused answer of the model.
  - A word the program knows ("Said", "An", "DAY", "Time") is read as somebody's name where a person
    stands: "told Said on June 2", "sent SAID the message", "SAID asked REYES". There a claim
    about a stranger of that name is refused; before, it could come out Supported. Known, open: in
    other places of a sentence ("SAID then asked REYES") such a name may still be read as a plain
    word.
  - A name right after an act ("DIAZ sent REYES a message", "asked REYES", "answered REYES") is the
    one it was done to, for every act the grammar lists, with "then", "also" or "back" between and
    in lists. A sender row of the model that names REYES there is refused, as after "told". Before,
    REYES's own message could make "DIAZ asked REYES, (quote)" supported, and a right "REYES sent
    DIAZ (quote)" contradicted. "REYES was sent (quote) by DIAZ" and "REYES received (quote) from
    DIAZ" are read the same way. A phone number or handle written there must be tested as whom the
    message went to; "sent @northstar an SMS" is not tested where "SMS" may mean two apps, as
    "texted @northstar an SMS" already was not.
- Where: PR #399
- Verified: `tests/test_told_or_typed.py`. 4,000 random logs against such claims, checked on the raw
  rows and a hidden list of what was said aloud: 216 wrong "contradicted" before, 0 now, and the
  same claims supported. Free replay (no model call, cloud container, 2026-12-29): 663 stored claims
  and 181 signed ones, no verdict moved.
  Who said it: `tests/test_written_to.py`, and 2,956 made-up claims with either side's name in the
  sender row: 72 wrong "supported" and 37 wrong "contradicted" before, 0 and 0 now, the same 108
  right ones supported. In that replay one claim (Android 13, D148) is not tested any more: the
  model named both sides as the sender; it was unproven before too.
- Open: a call of 0 seconds counts as such a call, so a claim beside a missed call stays open too. A
  call row that names nobody (but for a group call), or whose other number is tied to nobody, does
  not count, though it may be theirs: counting every such row would have left a rightly contradicted
  claim open. A claim with no date is not held open by any call. Still contradicted beside such a
  call, as before: "told Signal Mike" for a saved contact tied to no person, "by call, text or
  Signal", "on a call, REYES told DIAZ on Signal", and "REYES and ORLOV told DIAZ" where only one of
  the two had the call. "DIAZ said REYES stated (quote)" is still tied to DIAZ when the model's row
  names DIAZ. "Over the period from" and "at various times between" stay unread: reading
  them was taken out of this change, for later.
- Affects: capabilities (fewer wrong "contradicted"; fewer wrong "supported": the wrong side of a
  message, and strangers called "Said" or "DAY").
- Status doc: pending: section 2, filler 40: a claim that one party "told" the other some words
  stays unproven when no typed message settles it and the log holds a call in the claimed time that
  may be theirs; and a quoted message is never tied to the person the claim says it was sent to.
  Testability step 0.3.0 becomes 0.4.0 (it refuses the same "told" claims).
