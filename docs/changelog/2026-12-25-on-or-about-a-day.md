## 2026-12-25: "On or about March 13" is read as that day or one near it
- Changed: a claim that dates its act "on or about", "on or around", "about", "around" or
  "approximately" a full date is tested (`core/audit/about_a_day.py`, new; filler 35 to 36), also where
  the date is an end of a range ("from on or about March 10 to on or about March 21"). Read as the bare
  day, a message sent on March 12 said "on or about March 13" was Contradicted with no reviewer.
  Refused (filler 35), even a true claim had no record an examiner could accept.
  - The words are set aside once, before anything reads the claim, and put back in the words of each
    time range on that date. So every wording read with "on" is read with "on or about".
  - A record on the day, or in the range as written, passes, as with a plain date.
  - A check that fails or finds nothing there stays open. Its line says the date is approximate and
    names the nearest record that passes, its day and how many days off it is (time 1.6.4,
    caller 1.2.3, count 1.6.5, absence 1.4.2). "At most N" never passes, since a day near it may hold
    more.
  - The records an examiner is shown reach 3 days each side, the claimed day first (retriever 0.4.0).
    The claim page and the report (0.53.0) say beside a record how many days off it is.
  - No near miss is offered that would let an expert's confirmation say such a claim is wrong about
    its day, its time or who placed a call at that time (nearest record 1.1.1).
  - Not read: an absence, two separate days, a month, a part of a day ("on or about the evening of
    June 2"), and "a message about June 2", which may be its subject.
- Where: local only; goes on top of the change of the same date on the words beside a date
- Verified: `tests/test_about_a_day.py`. In a cloud container, 2026-12-25, with no model call:
  - "On or about" put before every plain date of the 663 stored and 181 signed practice claims (396 and
    151 have one): the same rows are read, no Supported or Unproven changes, and each Contradicted
    becomes Unproven, but for 24 that rest on who sent the message and read no date. The 5 and 14
    absences are not decided, on purpose.
  - 10,000 invented claims over random logs, the true record 0 to 5 days off: 0 wrong by code alone and
    0 wrong with an expert who accepts the true record.
  - The claims as written: no verdict changes. None of them writes "on or about".
  - The stored practice cases hold rows an older importer wrote, so a replay on them does not show
    what an importer change does to a verdict. On a fresh import of two of the phones one verdict
    differs from the stored case, and it is the right one: the replay of a final build imports its
    phones again.
- Open: a count with a stated number whose records are a day off cannot be Supported by accepting them;
  it stays Unproven. 3 days is a choice, not a measured or legal bound. A record further off can still
  be accepted by an expert when the page shows it.
- Affects: capabilities (these claims are tested, and never Contradicted by the date alone); no
  privacy or performance change; no customer-facing claim change.
- Status doc: pending: section 2, filler 36 "'on or about' a day passes on that day, stays open on
  every other, and shows the examiner the records within 3 days of it".
