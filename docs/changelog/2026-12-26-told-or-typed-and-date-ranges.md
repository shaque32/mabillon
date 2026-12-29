## 2026-12-26: Words "told" to somebody may have been said on a call; more date ranges are read (#399)
- Changed: filler 39 to 40.
  - "On June 2, REYES told DIAZ, (quote)" names no message and no app. When the typed words fail it
    (sent another day, or by somebody else) and the log holds a call in the claimed time that is or
    may be between the two, the claim is left untested and stays unproven, and the reason names the
    call: the words may have been said on it, and no record shows what was said. Before, it was
    contradicted. A call counts when its other side is blank, when it is on the same phone numbers
    in another app, when it was under way in the claimed time, or when it has no usable time. A
    call between two listeners, without the speaker, does not count. "REYES said, (quote)" names one
    person, so any call of theirs, or on their phone, counts. With no such call, with an app or a
    word for a message in the claim ("told DIAZ on Signal", not "on a Signal call"
    or "on a group call"; "wrote to DIAZ"), or with the words typed that day, nothing changes (`core/audit/told_or_typed.py`).
    The testability step does the same (0.3.0 to 0.4.0; still off by default).
    An identity link decided after an audit makes verify-bundle say its tries were not re-run.
  - Such a claim's page and report say that typed words were found and do not fit, and that a call
    may hold the words, not "no record was searched". The next step, the label's second part and
    rule 3a's plain line now say "no check settles" the claim for every untested one (report
    0.54.1).
  - A word the program knows ("Said", "An", "DAY", "Time") is read as somebody's name where a person
    stands: "told Said on June 2". A claim about a stranger of that name is refused. Before, it
    could come out Supported.
  - "Over the period from June 2 to June 9", "in the time period from", "in the period of time
    from", "at various times between" and "on several occasions between" are read as the range they
    write (`core/audit/plain_sentence.py`). Not "on fewer than three occasions", which no contact at
    all would fit, and not "had no contact at various times", which leaves room for some.
- Where: PR #399
- Verified: `tests/test_told_or_typed.py`, `tests/test_own_date_and_length.py`. 4,000 random logs
  against such claims, checked on the raw rows and a hidden list of what was said aloud: 216 wrong
  "contradicted" before, 0 now, and the same claims supported. Free replay (no model call, cloud
  container, 2026-12-29): 663 stored claims and 181 signed ones, no verdict moved.
- Open: a call of 0 seconds counts as such a call, so a claim beside a missed call stays open too.
  A call row that names nobody, or whose other number is tied to nobody, does not count, though
  it may be theirs: counting every such row would have left a rightly contradicted claim open. A claim
  with no date is not held open by any call. "Between the dates of" and "on various dates from"
  stay unread.
- Affects: capabilities (fewer wrong "contradicted"; more claims about a stretch of time are tested).
- Status doc: pending: section 2, filler 40: a claim that one party "told" the other some words
  stays unproven when no typed message settles it and the log holds a call in the claimed time
  that may be theirs;
  "over the period from" and "at various times between" are read as the range they write.
